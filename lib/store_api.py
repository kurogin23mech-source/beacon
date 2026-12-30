from __future__ import annotations

import hashlib
import json
import os
import threading
import time


MIRROR_ORIGIN_READ = "read"
MIRROR_ORIGIN_SAVE = "save"

MIRROR_REASON_CREATED = "が無かったので作成しました"
MIRROR_REASON_REFRESHED = "が最新ではなかったので追従しました"
MIRROR_REASON_FAILED = "を更新できませんでした"


class ConflictError(RuntimeError):
    pass


class StoreApi:
    _load_baseline: dict = {}

    _POLL_INTERVAL = 5.0
    _WS_RECONNECT_BASE = 1.0
    _WS_RECONNECT_MAX = 30.0

    def __init__(self, api_url: str, project_id: str, token: str = "",
                 mirror_path: str | None = None):
        from api_client import ApiClient
        self._client = ApiClient(api_url, token)
        self._api_url = api_url
        self._project_id = project_id
        self._token = token
        self._last_hash: str | None = None
        self._ws_client = None
        self._ws_changed = False
        self._ws_data: dict | None = None
        self._ws_lock = threading.Lock()
        self._watching = False
        self._ws_stop = threading.Event()
        self._ws_reconnect_attempts = 0
        self._last_poll_time = 0.0
        self._mirror_path = mirror_path
        self._mirror_write_disclosed = set()

    def load_project(self) -> dict:
        with self._ws_lock:
            if self._ws_data is not None:
                data = self._ws_data
                self._ws_data = None
                self._last_hash = self._hash(data)
                StoreApi._load_baseline[self._project_id] = self._last_hash
                self._write_mirror(data, origin=MIRROR_ORIGIN_READ)
                return data
        data = self._client.get_project(self._project_id)
        self._last_hash = self._hash(data)
        StoreApi._load_baseline[self._project_id] = self._last_hash
        self._write_mirror(data, origin=MIRROR_ORIGIN_READ)
        return data

    def apply(self, op, *, validate: bool = True):
        raise NotImplementedError(
            "StoreApi.apply is not used — cloud writes go through "
            "operations.apply_operation (Firestore transaction), not store.apply")

    def save_project(self, data: dict) -> None:
        baseline = StoreApi._load_baseline.get(self._project_id)
        if baseline is not None:
            try:
                current = self._client.get_project(self._project_id)
            except (RuntimeError, ConnectionError):
                current = None
            if current is not None and self._hash(current) != baseline:
                raise ConflictError(
                    "Cloud project changed since it was read — aborting to "
                    "avoid overwriting another writer's changes. "
                    "Re-run the command."
                )
        self._client.put_project(self._project_id, data)
        self._last_hash = self._hash(data)
        StoreApi._load_baseline[self._project_id] = self._last_hash
        self._write_mirror(data, origin=MIRROR_ORIGIN_SAVE)

    def _write_mirror(self, data: dict, *, origin: str) -> None:
        if origin not in (MIRROR_ORIGIN_READ, MIRROR_ORIGIN_SAVE):
            raise ValueError(
                "_write_mirror(origin=...) must be one of "
                f"{MIRROR_ORIGIN_READ!r} / {MIRROR_ORIGIN_SAVE!r}, got {origin!r}")
        mirror_path = getattr(self, "_mirror_path", None)
        if not mirror_path:
            return
        import local_writer
        outcome = local_writer.write_mirror_if_changed(mirror_path, data)
        if outcome == local_writer.MIRROR_UNCHANGED:
            return
        if outcome == local_writer.MIRROR_FAILED:
            self._disclose_mirror_write(mirror_path, MIRROR_REASON_FAILED)
            return
        if origin == MIRROR_ORIGIN_READ:
            self._disclose_mirror_write(
                mirror_path,
                MIRROR_REASON_CREATED if outcome == local_writer.MIRROR_CREATED
                else MIRROR_REASON_REFRESHED)

    def _disclose_mirror_write(self, mirror_path: str, reason: str) -> None:
        said = getattr(self, "_mirror_write_disclosed", None)
        if said is None:
            said = set()
            self._mirror_write_disclosed = said
        if reason in said:
            return
        said.add(reason)
        import sys
        print(f"[beacon] 手元のミラー ({mirror_path}) {reason} "
              f"(記録は変更していません)。", file=sys.stderr)

    def has_changed(self) -> bool:
        with self._ws_lock:
            if self._ws_client is not None:
                if self._ws_changed:
                    self._ws_changed = False
                    return True
                return False

        now = time.monotonic()
        if now - self._last_poll_time < self._POLL_INTERVAL:
            return False
        self._last_poll_time = now

        try:
            data = self._client.get_project(self._project_id)
        except (RuntimeError, ConnectionError):
            return False
        current_hash = self._hash(data)
        if self._last_hash is None:
            self._last_hash = current_hash
            return True
        if current_hash != self._last_hash:
            self._last_hash = current_hash
            return True
        return False

    def start_watching(self) -> None:
        if self._watching:
            return
        self._watching = True
        self._ws_stop.clear()
        self._ws_reconnect_attempts = 0
        self._connect_ws()

    def _connect_ws(self) -> None:
        if self._ws_stop.is_set():
            return

        from ws_client import WebSocketClient

        ws_scheme = "wss" if self._api_url.startswith("https") else "ws"
        http_part = self._api_url.split("://", 1)[1] if "://" in self._api_url else self._api_url
        base = http_part.rstrip("/")
        token = self._token() if callable(self._token) else self._token
        token_param = f"?token={token}" if token else ""
        ws_url = f"{ws_scheme}://{base}/ws/projects/{self._project_id}{token_param}"

        def on_message(text: str):
            try:
                msg = json.loads(text)
            except json.JSONDecodeError:
                return
            if msg.get("type") == "project":
                data = msg.get("data", {})
                with self._ws_lock:
                    self._ws_data = data
                    self._ws_changed = True
                    self._ws_reconnect_attempts = 0

        def on_error(e: Exception):
            with self._ws_lock:
                self._ws_client = None
            if self._watching and not self._ws_stop.is_set():
                self._schedule_reconnect()

        client = WebSocketClient(ws_url, on_message=on_message, on_error=on_error)
        with self._ws_lock:
            self._ws_client = client
        client.connect()

    def _schedule_reconnect(self) -> None:
        delay = min(
            self._WS_RECONNECT_BASE * (2 ** self._ws_reconnect_attempts),
            self._WS_RECONNECT_MAX,
        )
        self._ws_reconnect_attempts += 1

        def reconnect():
            if not self._ws_stop.wait(delay):
                self._connect_ws()

        t = threading.Thread(target=reconnect, daemon=True)
        t.start()

    def stop_watching(self) -> None:
        self._watching = False
        self._ws_stop.set()
        with self._ws_lock:
            client = self._ws_client
            self._ws_client = None
        if client is not None:
            client.close()

    def is_cloud(self) -> bool:
        return True

    def purge_entry(self, entry_id: str, *,
                    reason: str, index: int | None = None) -> dict:
        try:
            response = self._client.purge_entry(
                self._project_id, entry_id, reason=reason, index=index,
            )
        except RuntimeError as e:
            msg = str(e)
            if "404" in msg or "not found" in msg.lower():
                raise ValueError(f"Entry '{entry_id}' not found") from e
            if "403" in msg or "forbidden" in msg.lower():
                raise ValueError(
                    "Permission denied: only the project owner can "
                    "purge entries"
                ) from e
            if "400" in msg:
                raise ValueError(str(e)) from e
            raise
        return {
            "purged": response,
            "still_dirty": False,
            "dup_report": {},
        }

    def purge_operation(self, op_id: str, *,
                        reason: str, index: int | None = None) -> dict:
        try:
            response = self._client.purge_operation(
                self._project_id, op_id, reason=reason, index=index,
            )
        except RuntimeError as e:
            msg = str(e)
            if "404" in msg or "not found" in msg.lower():
                raise ValueError(f"Operation '{op_id}' not found") from e
            if "403" in msg or "forbidden" in msg.lower():
                raise ValueError(
                    "Permission denied: only the project owner can "
                    "purge operations"
                ) from e
            if "400" in msg:
                raise ValueError(str(e)) from e
            raise
        return {
            "purged": response,
            "still_dirty": False,
            "dup_report": {},
        }

    def upsert_session_log(self, session_id: str, body: dict) -> bool:
        try:
            self._client.upsert_session_log(self._project_id, session_id, body)
            return True
        except (RuntimeError, ConnectionError):
            return False

    def list_session_ids(self) -> list[str]:
        try:
            rows = self._client.list_sessions(self._project_id) or []
        except (RuntimeError, ConnectionError):
            return []
        return [r.get("session_id") for r in rows if r.get("session_id")]

    def get_session_log(self, session_id: str) -> dict | None:
        try:
            return self._client.get_session_log(self._project_id, session_id)
        except (RuntimeError, ConnectionError):
            return None

    def list_session_logs(self, limit: int = 0) -> list[dict]:
        try:
            return self._client.list_session_logs(
                self._project_id, limit=limit
            ) or []
        except (RuntimeError, ConnectionError):
            return []

    def purge_milestone(self, ms_id: str, *,
                        reason: str, index: int | None = None) -> dict:
        try:
            response = self._client.purge_milestone(
                self._project_id, ms_id, reason=reason, index=index,
            )
        except RuntimeError as e:
            msg = str(e)
            if "404" in msg or "not found" in msg.lower():
                raise ValueError(f"Milestone '{ms_id}' not found") from e
            if "403" in msg or "forbidden" in msg.lower():
                raise ValueError(
                    "Permission denied: only the project owner can "
                    "purge milestones"
                ) from e
            if "400" in msg:
                raise ValueError(str(e)) from e
            raise
        return {
            "purged": response,
            "still_dirty": False,
            "dup_report": {},
        }

    def get_milestone(self, ms_id: str) -> dict:
        try:
            return self._client.get_milestone(self._project_id, ms_id)
        except RuntimeError as e:
            if "404" in str(e):
                raise ValueError(f"Milestone '{ms_id}' not found") from e
            raise
    def create_org(self, *, name: str, creator_user_id: str = "",
                   creator_email: str = "") -> dict:
        return self._client.create_org(name=name)

    def list_orgs(self, *, user_id: str | None = None) -> list[dict]:
        return self._client.list_orgs()

    def get_org(self, org_id: str) -> dict:
        try:
            return self._client.get_org(org_id)
        except RuntimeError as e:
            if "404" in str(e):
                raise ValueError(f"org '{org_id}' not found") from e
            raise

    def add_org_member(self, org_id: str, *, email: str,
                       role: str = "member") -> dict:
        try:
            return self._client.add_org_member(org_id, email=email, role=role)
        except RuntimeError as e:
            if "404" in str(e):
                raise ValueError(str(e)) from e
            raise

    def remove_org_member(self, org_id: str, *, target: str) -> dict:
        try:
            return self._client.remove_org_member(org_id, target=target)
        except RuntimeError as e:
            if "404" in str(e):
                raise ValueError(str(e)) from e
            raise

    def delete_org(self, org_id: str) -> dict:
        try:
            return self._client.delete_org(org_id)
        except RuntimeError as e:
            if "404" in str(e):
                raise ValueError(str(e)) from e
            raise

    def rehome_project(self, project_id: str, *, target_org_id: str) -> dict:
        try:
            return self._client.rehome_project(
                project_id, target_org_id=target_org_id)
        except RuntimeError as e:
            if "404" in str(e):
                raise ValueError(str(e)) from e
            raise

    def list_documents(self) -> list:
        try:
            return self._client.list_documents(self._project_id)
        except (RuntimeError, ConnectionError):
            return []

    def get_document(self, doc_id: str) -> dict:
        try:
            return self._client.get_document(self._project_id, doc_id)
        except (RuntimeError, ConnectionError):
            return {}

    def delete_document(self, doc_id: str) -> bool:
        try:
            self._client.delete_document(self._project_id, doc_id)
            return True
        except (RuntimeError, ConnectionError):
            return False

    @staticmethod
    def _hash(data: dict) -> str:
        return hashlib.md5(json.dumps(data, sort_keys=True).encode()).hexdigest()
