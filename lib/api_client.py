from __future__ import annotations

import json
import os as _os
import ssl as _ssl
import time as _time
import urllib.parse
import urllib.request
import urllib.error


_CAFILE_ENV = "BEACON_API_CAFILE"
_SSL_CONTEXT = None


def _get_ssl_context() -> "_ssl.SSLContext":
    global _SSL_CONTEXT
    if _SSL_CONTEXT is not None:
        return _SSL_CONTEXT
    cafile = _os.environ.get(_CAFILE_ENV, "").strip() or None
    if cafile is None:
        try:
            import certifi

            cafile = certifi.where()
        except Exception:
            cafile = None
    try:
        _SSL_CONTEXT = _ssl.create_default_context(cafile=cafile)
    except Exception:
        _SSL_CONTEXT = _ssl.create_default_context()
    return _SSL_CONTEXT


_CIRCUIT_LOCK_ENV = "BEACON_API_CIRCUIT_BREAKER_DISABLE"
_CIRCUIT_WINDOW_ENV = "BEACON_API_CIRCUIT_WINDOW_SECONDS"
_CIRCUIT_THRESHOLD_ENV = "BEACON_API_CIRCUIT_THRESHOLD"
_CIRCUIT_COOLDOWN_ENV = "BEACON_API_CIRCUIT_COOLDOWN_SECONDS"

_DEFAULT_CIRCUIT_WINDOW = 60.0
_DEFAULT_CIRCUIT_THRESHOLD = 3
_DEFAULT_CIRCUIT_COOLDOWN = 60.0

_recent_429_timestamps: list[float] = []
_circuit_open_until: float = 0.0


def _circuit_enabled() -> bool:
    return _os.environ.get(_CIRCUIT_LOCK_ENV, "").strip() != "1"


def _circuit_window() -> float:
    raw = _os.environ.get(_CIRCUIT_WINDOW_ENV, "").strip()
    if raw:
        try:
            v = float(raw)
            if v > 0:
                return v
        except ValueError:
            pass
    return _DEFAULT_CIRCUIT_WINDOW


def _circuit_threshold() -> int:
    raw = _os.environ.get(_CIRCUIT_THRESHOLD_ENV, "").strip()
    if raw:
        try:
            v = int(raw)
            if v > 0:
                return v
        except ValueError:
            pass
    return _DEFAULT_CIRCUIT_THRESHOLD


def _circuit_cooldown() -> float:
    raw = _os.environ.get(_CIRCUIT_COOLDOWN_ENV, "").strip()
    if raw:
        try:
            v = float(raw)
            if v > 0:
                return v
        except ValueError:
            pass
    return _DEFAULT_CIRCUIT_COOLDOWN


def _circuit_check_and_raise() -> None:
    if not _circuit_enabled():
        return
    now = _time.monotonic()
    if now < _circuit_open_until:
        remaining = _circuit_open_until - now
        raise RuntimeError(
            "API circuit open (recent 429 storm); cooling down for "
            f"{remaining:.1f}s. Set "
            "BEACON_API_CIRCUIT_BREAKER_DISABLE=1 to override."
        )


def _circuit_record_429() -> None:
    if not _circuit_enabled():
        return
    global _circuit_open_until
    now = _time.monotonic()
    window = _circuit_window()
    _recent_429_timestamps.append(now)
    cutoff = now - window
    while _recent_429_timestamps and _recent_429_timestamps[0] < cutoff:
        _recent_429_timestamps.pop(0)
    if len(_recent_429_timestamps) >= _circuit_threshold():
        _circuit_open_until = now + _circuit_cooldown()


def _circuit_reset_for_tests() -> None:
    global _circuit_open_until
    _recent_429_timestamps.clear()
    _circuit_open_until = 0.0


class ApiClient:
    def __init__(self, base_url: str, token=""):
        self._base_url = base_url.rstrip("/")
        self._token = token

    def _get_token(self) -> str:
        if callable(self._token):
            return self._token()
        return self._token

    def _guard_base_url(self) -> str:
        return getattr(self, "_base_url", "")

    def _guard_bus_write(self) -> None:
        import cloud_write_guard
        cloud_write_guard.guard_prod_bus_write(self._guard_base_url())

    def _guard_read(self) -> None:
        import cloud_write_guard
        cloud_write_guard.guard_prod_read(self._guard_base_url())

    def _guard_decision_write(self) -> None:
        import cloud_write_guard
        cloud_write_guard.guard_prod_decision_write(self._guard_base_url())

    def _guard_write(self, method: str = "", path: str = "") -> None:
        import cloud_write_guard
        cloud_write_guard.guard_prod_write(
            self._guard_base_url(), method=method, path=path)

    def _request(self, method: str, path: str, body: dict | None = None,
                 *, extra_headers: dict | None = None) -> dict:
        _circuit_check_and_raise()
        if (method or "").upper() == "GET":
            self._guard_read()
        else:
            self._guard_write(method, path)

        url = f"{self._base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        for _hk, _hv in (extra_headers or {}).items():
            req.add_header(_hk, _hv)
        token = self._get_token()
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        import os as _os
        sid = _os.environ.get("BEACON_SESSION_ID", "").strip()
        if not sid:
            try:
                import session as _session
                sid = (_session.resolve_active_session_id() or "").strip()
            except Exception:
                sid = ""
        if sid:
            req.add_header("X-Beacon-Session", sid)

        try:
            with urllib.request.urlopen(
                req, timeout=30, context=_get_ssl_context()
            ) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(error_body).get("detail", error_body)
            except (json.JSONDecodeError, AttributeError):
                detail = error_body
            if e.code == 429:
                _circuit_record_429()
            raise RuntimeError(f"API error {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise ConnectionError(
                f"Cannot connect to API ({self._base_url}): {e.reason}"
            ) from e
        except OSError as e:
            raise ConnectionError(
                f"Network error ({self._base_url}): {e}"
            ) from e

    def get(self, path: str) -> dict:
        return self._request("GET", path)

    def post(self, path: str, body: dict | None = None,
             *, extra_headers: dict | None = None) -> dict:
        if extra_headers is not None:
            return self._request("POST", path, body, extra_headers=extra_headers)
        return self._request("POST", path, body)

    def put(self, path: str, body: dict) -> dict:
        return self._request("PUT", path, body)

    def patch(self, path: str, body: dict) -> dict:
        return self._request("PATCH", path, body)

    def delete(self, path: str, body: dict | None = None) -> dict:
        return self._request("DELETE", path, body)

    def list_projects(self) -> list:
        return self.get("/api/projects")

    def me_list_projects(self) -> list:
        return self.get("/api/me/projects")

    def me_recap(self, *, from_date: str = "", to_date: str = "",
                 limit: int = 0) -> dict:
        q = []
        if from_date:
            q.append(f"from={urllib.parse.quote(from_date, safe='')}")
        if to_date:
            q.append(f"to={urllib.parse.quote(to_date, safe='')}")
        if limit:
            q.append(f"limit={int(limit)}")
        qs = ("?" + "&".join(q)) if q else ""
        return self.get(f"/api/me/recap{qs}")

    def me_upsert_machine(
        self, fingerprint: str, *, hostname: str = "", agent: str = ""
    ) -> dict:
        body = {"fingerprint": fingerprint}
        if hostname:
            body["hostname"] = hostname
        if agent:
            body["agent"] = agent
        return self.post("/api/me/machine", body)

    def me_heartbeat(
        self,
        project_id: str,
        machine_id: str,
        parent_pid: int,
        *,
        cwd: str = "",
        branch: str = "",
        focus_milestone: str = "",
        agent: dict | None = None,
    ) -> dict:
        body: dict = {
            "project_id": project_id,
            "machine_id": machine_id,
            "parent_pid": parent_pid,
        }
        if cwd:
            body["cwd"] = cwd
        if branch:
            body["branch"] = branch
        if focus_milestone:
            body["focus_milestone"] = focus_milestone
        if agent:
            body["agent"] = agent
        return self.post("/api/me/heartbeat", body)

    def get_project(self, project_id: str) -> dict:
        return self.get(f"/api/projects/{project_id}")

    def put_project(self, project_id: str, data: dict) -> dict:
        import cloud_write_guard
        cloud_write_guard.guard_prod_project_write(self._guard_base_url())
        return self.put(f"/api/projects/{project_id}", data)

    def create_project(self, project_id: str, name: str, objective: str = "") -> dict:
        import cloud_write_guard
        cloud_write_guard.guard_prod_project_write(self._guard_base_url())
        return self.post(f"/api/projects/{project_id}",
                         {"name": name, "objective": objective})

    def list_documents(self, project_id: str) -> list:
        return self.get(f"/api/projects/{project_id}/documents")

    def get_document(self, project_id: str, doc_id: str) -> dict:
        return self.get(f"/api/projects/{project_id}/documents/{urllib.parse.quote(doc_id, safe='')}")

    def create_document(self, project_id: str, title: str, content: str,
                        scope: str | None = None) -> dict:
        body = {"title": title, "content": content}
        if scope:
            body["scope"] = scope
        return self.post(f"/api/projects/{project_id}/documents", body)

    def update_document(self, project_id: str, doc_id: str, title: str, content: str,
                        scope: str | None = None) -> dict:
        body = {"title": title, "content": content}
        if scope:
            body["scope"] = scope
        return self.put(f"/api/projects/{project_id}/documents/{urllib.parse.quote(doc_id, safe='')}", body)

    def put_document(self, project_id: str, doc_id: str, title: str, content: str,
                     scope: str | None = None) -> dict:
        body = {"title": title, "content": content}
        if scope:
            body["scope"] = scope
        return self.put(f"/api/projects/{project_id}/documents/{urllib.parse.quote(doc_id, safe='')}", body)

    def delete_document(self, project_id: str, doc_id: str, reason: str = "") -> dict:
        body = {"reason": reason} if reason else None
        return self.delete(
            f"/api/projects/{project_id}/documents/{urllib.parse.quote(doc_id, safe='')}",
            body,
        )

    def upload_document_image(self, project_id: str, local_path: str) -> dict:
        _circuit_check_and_raise()
        self._guard_write("POST", "/documents/images")

        import os as _os
        import mimetypes as _mt
        import uuid as _uuid

        with open(local_path, "rb") as f:
            file_bytes = f.read()
        filename = _os.path.basename(local_path)
        content_type = _mt.guess_type(filename)[0] or "application/octet-stream"

        boundary = f"----BeaconCli{_uuid.uuid4().hex}"
        body_parts: list[bytes] = []
        body_parts.append(f"--{boundary}\r\n".encode())
        body_parts.append(
            (
                f"Content-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode()
        )
        body_parts.append(file_bytes)
        body_parts.append(f"\r\n--{boundary}--\r\n".encode())
        body = b"".join(body_parts)

        url = (
            f"{self._base_url}/api/projects/"
            f"{urllib.parse.quote(project_id, safe='')}/documents/images"
        )
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        token = self._get_token()
        if token:
            req.add_header("Authorization", f"Bearer {token}")

        try:
            with urllib.request.urlopen(
                req, timeout=60, context=_get_ssl_context()
            ) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(error_body).get("detail", error_body)
            except (json.JSONDecodeError, AttributeError):
                detail = error_body
            if e.code == 429:
                _circuit_record_429()
            raise RuntimeError(f"API error {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise ConnectionError(
                f"Cannot connect to API ({self._base_url}): {e.reason}"
            ) from e

    def get_milestone(self, project_id: str, ms_id: str) -> dict:
        return self.get(
            f"/api/projects/{project_id}/milestones/"
            f"{urllib.parse.quote(ms_id, safe='')}"
        )

    def purge_milestone(self, project_id: str, ms_id: str, *,
                        reason: str, index: int | None = None) -> dict:
        body: dict = {"reason": reason}
        if index is not None:
            body["index"] = index
        return self.post(
            f"/api/projects/{project_id}/milestones/"
            f"{urllib.parse.quote(ms_id, safe='')}/purge",
            body,
        )

    def purge_entry(self, project_id: str, entry_id: str, *,
                    reason: str, index: int | None = None) -> dict:
        body: dict = {"reason": reason}
        if index is not None:
            body["index"] = index
        return self.post(
            f"/api/projects/{project_id}/entries/"
            f"{urllib.parse.quote(entry_id, safe='')}/purge",
            body,
        )

    def purge_operation(self, project_id: str, op_id: str, *,
                        reason: str, index: int | None = None) -> dict:
        body: dict = {"reason": reason}
        if index is not None:
            body["index"] = index
        return self.post(
            f"/api/projects/{project_id}/operations/"
            f"{urllib.parse.quote(op_id, safe='')}/purge",
            body,
        )

    def operation_approve(self, project_id: str, op_id: str, *,
                          spec_doc_id: str,
                          ttl_seconds: int | None = None) -> dict:
        body: dict = {"spec_doc_id": spec_doc_id}
        if ttl_seconds is not None:
            body["ttl_seconds"] = ttl_seconds
        return self.post(
            f"/api/projects/{project_id}/operations/"
            f"{urllib.parse.quote(op_id, safe='')}/envelopes",
            body,
        )

    def operation_revoke(self, project_id: str, op_id: str,
                         envelope_id: str, *, reason: str) -> dict:
        return self.post(
            f"/api/projects/{project_id}/operations/"
            f"{urllib.parse.quote(op_id, safe='')}/envelopes/"
            f"{urllib.parse.quote(envelope_id, safe='')}/revoke",
            {"reason": reason},
        )

    def list_operation_envelopes(self, project_id: str, op_id: str, *,
                                 status: str | None = None) -> list:
        suffix = f"?status={urllib.parse.quote(status)}" if status else ""
        return self.get(
            f"/api/projects/{project_id}/operations/"
            f"{urllib.parse.quote(op_id, safe='')}/envelopes{suffix}"
        )

    def save_retro(self, project_id: str, week: str, content: str) -> dict:
        return self.post(f"/api/projects/{project_id}/retros/{week}",
                         {"content": content})

    def record_decision(self, project_id: str, decision: dict) -> dict:
        self._guard_decision_write()
        return self.post(f"/api/projects/{project_id}/decisions", decision)

    def list_decisions(self, project_id: str, *, kind: str = "",
                       limit: int = 100, since: str = "", session: str = "",
                       target: str = "") -> dict:
        q = []
        if kind:
            q.append(f"kind={urllib.parse.quote(kind, safe='')}")
        if limit:
            q.append(f"limit={int(limit)}")
        if since:
            q.append(f"since={urllib.parse.quote(since, safe='')}")
        if session:
            q.append(f"session={urllib.parse.quote(session, safe='')}")
        if target:
            q.append(f"target={urllib.parse.quote(target, safe='')}")
        qs = ("?" + "&".join(q)) if q else ""
        return self.get(f"/api/projects/{project_id}/decisions{qs}")

    def add_note(self, project_id: str, note: dict) -> dict:
        return self.post(f"/api/projects/{project_id}/notes", note)

    def list_notes(self, project_id: str) -> list:
        return self.get(f"/api/projects/{project_id}/notes")

    def clear_notes(self, project_id: str) -> dict:
        return self.delete(f"/api/projects/{project_id}/notes")

    def upsert_session(self, project_id: str, session_id: str, data: dict) -> dict:
        return self.put(
            f"/api/projects/{project_id}/sessions/{urllib.parse.quote(session_id, safe='')}",
            data,
        )

    def list_sessions(self, project_id: str, *, user_id: str = "",
                      machine: str = "", agent: str = "",
                      cwd: str = "", agent_kind: str = "",
                      live_only: bool = False, since_minutes: int = 5,
                      healthy_only: bool = False) -> list:
        qs = []
        if user_id:
            qs.append(f"user_id={urllib.parse.quote(user_id)}")
        if machine:
            qs.append(f"machine={urllib.parse.quote(machine)}")
        if agent:
            qs.append(f"agent={urllib.parse.quote(agent)}")
        if cwd:
            qs.append(f"cwd={urllib.parse.quote(cwd)}")
        if agent_kind:
            qs.append(f"agent_kind={urllib.parse.quote(agent_kind)}")
        if live_only:
            qs.append("live_only=true")
            qs.append(f"since_minutes={since_minutes}")
        if healthy_only:
            qs.append("healthy_only=true")
        suffix = "?" + "&".join(qs) if qs else ""
        return self.get(f"/api/projects/{project_id}/sessions{suffix}")

    def list_user_sessions(self, *, live_only: bool = False,
                           since_minutes: int = 5, healthy_only: bool = False,
                           machine: str = "", agent: str = "") -> list:
        qs = []
        if live_only:
            qs.append("live_only=true")
            qs.append(f"since_minutes={since_minutes}")
        if healthy_only:
            qs.append("healthy_only=true")
        if machine:
            qs.append(f"machine={urllib.parse.quote(machine)}")
        if agent:
            qs.append(f"agent={urllib.parse.quote(agent)}")
        suffix = "?" + "&".join(qs) if qs else ""
        return self.get(f"/api/me/sessions{suffix}")

    def upsert_session_log(self, project_id: str, session_id: str, data: dict) -> dict:
        return self.put(
            f"/api/projects/{project_id}/session_logs/{urllib.parse.quote(session_id, safe='')}",
            data,
        )

    def get_session_log(self, project_id: str, session_id: str) -> dict:
        return self.get(
            f"/api/projects/{project_id}/session_logs/{urllib.parse.quote(session_id, safe='')}"
        )

    def list_session_logs(self, project_id: str, limit: int = 0) -> list:
        suffix = f"?limit={limit}" if limit else ""
        return self.get(f"/api/projects/{project_id}/session_logs{suffix}")

    def post_bus_event(self, project_id: str, channel: str, *,
                       sender_session_id: str = "", payload: dict | None = None,
                       delivery: str = "propose-to-ai",
                       envelope: dict | None = None,
                       requested_action: str | None = None,
                       context: str = "", rationale: str = "",
                       client_event_id: str = "",
                       is_retry: bool = False,
                       max_retries: int = 2) -> dict:
        self._guard_bus_write()
        body = {
            "channel": channel,
            "sender_session_id": sender_session_id,
            "payload": payload or {},
            "delivery": delivery,
        }
        if envelope is not None:
            body["envelope"] = envelope
        if requested_action is not None:
            body["requested_action"] = requested_action
        if context:
            body["context"] = context
        if rationale:
            body["rationale"] = rationale
        import secrets as _secrets
        import time as _time
        key = client_event_id or f"ce-{int(_time.time())}-{_secrets.token_hex(4)}"
        body["client_event_id"] = key
        if is_retry:
            body["is_retry"] = True
        path = f"/api/projects/{project_id}/bus"
        attempt = 0
        while True:
            try:
                resp = self.post(path, body)
                if isinstance(resp, dict):
                    resp.setdefault("client_event_id", key)
                return resp
            except (ConnectionError, TimeoutError):
                attempt += 1
                if attempt > max_retries:
                    raise
                body["is_retry"] = True
                _time.sleep(min(2 ** attempt, 4))

    def issue_bus_envelope(self, project_id: str, *, tier: str,
                           actions_authorized: list[str] | None = None,
                           scope: str | None = None,
                           data_class: str = "free",
                           conversation_id: str | None = None,
                           in_reply_to: str | None = None,
                           chain_depth: int = 0,
                           ttl_seconds: int = 3600,
                           consent_claim: dict | None = None) -> dict:
        self._guard_bus_write()
        body = {
            "tier": tier,
            "actions_authorized": actions_authorized or [],
            "data_class": data_class,
            "chain_depth": chain_depth,
            "ttl_seconds": ttl_seconds,
        }
        if scope is not None:
            body["scope"] = scope
        if conversation_id is not None:
            body["conversation_id"] = conversation_id
        if in_reply_to is not None:
            body["in_reply_to"] = in_reply_to
        if consent_claim is not None:
            body["recipient_confirmed"] = consent_claim
        return self.post(f"/api/projects/{project_id}/bus/envelope/issue", body)

    def archive_project(self, project_id: str, envelope: dict) -> dict:
        import base64 as _b64
        env_b64 = _b64.b64encode(
            json.dumps(envelope).encode("utf-8")
        ).decode("ascii")
        return self.post(
            f"/api/projects/{project_id}/archive",
            None,
            extra_headers={"X-Beacon-Envelope": env_b64},
        )

    def claim_operation_fire(self, project_id: str, op_id: str,
                             session_id: str = "") -> dict:
        return self.post(
            f"/api/projects/{project_id}/operation-fires/{op_id}/claim",
            {"session_id": session_id},
        )

    def list_bus_audit(self, project_id: str, *, since: str = "",
                       limit: int = 100) -> list:
        qs = []
        if since:
            qs.append(f"since={urllib.parse.quote(since)}")
        if limit:
            qs.append(f"limit={limit}")
        suffix = "?" + "&".join(qs) if qs else ""
        return self.get(f"/api/projects/{project_id}/bus/audit{suffix}")

    def list_bus_events(self, project_id: str, *, since: str = "",
                        channel: str = "", limit: int = 100) -> list:
        qs = []
        if since:
            qs.append(f"since={urllib.parse.quote(since)}")
        if channel:
            qs.append(f"channel={urllib.parse.quote(channel)}")
        if limit:
            qs.append(f"limit={limit}")
        suffix = "?" + "&".join(qs) if qs else ""
        return self.get(f"/api/projects/{project_id}/bus{suffix}")

    def list_unread_bus_events(self, project_id: str, recipient_id: str, *,
                               channel: str = "", limit: int = 100) -> list:
        qs = [f"recipient_id={urllib.parse.quote(recipient_id)}"]
        if channel:
            qs.append(f"channel={urllib.parse.quote(channel)}")
        if limit:
            qs.append(f"limit={limit}")
        return self.get(f"/api/projects/{project_id}/bus/unread?" + "&".join(qs))

    def advance_bus_cursor(self, project_id: str, recipient_id: str,
                           last_seen_at: str) -> dict:
        self._guard_bus_write()
        return self.post(
            f"/api/projects/{project_id}/bus/cursors/{recipient_id}",
            {"last_seen_at": last_seen_at},
        )

    def get_bus_cursor(self, project_id: str, recipient_id: str) -> dict:
        return self.get(f"/api/projects/{project_id}/bus/cursors/{recipient_id}")

    def get_bus_event(self, project_id: str, event_id: str) -> dict:
        return self.get(
            f"/api/projects/{project_id}/bus/{urllib.parse.quote(event_id)}"
        )

    def ack_bus_event_receipt(self, project_id: str, event_id: str, *,
                              stage: str, recipient_session_id: str) -> dict:
        self._guard_bus_write()
        return self.post(
            f"/api/projects/{project_id}/bus/{urllib.parse.quote(event_id)}/ack",
            {"stage": stage, "recipient_session_id": recipient_session_id},
        )

    def list_dm_approval_history(self, project_id: str, *,
                                  limit: int = 50) -> list[dict]:
        suffix = f"?limit={int(limit)}" if limit else ""
        return self.get(
            f"/api/projects/{urllib.parse.quote(project_id, safe='')}"
            f"/dm/approval/history{suffix}"
        )

    def respond_dm_approval(self, project_id: str, event_id: str, *,
                            decision: str) -> dict:
        self._guard_bus_write()
        return self.post(
            f"/api/projects/{project_id}/dm/approval/"
            f"{urllib.parse.quote(event_id)}",
            {"decision": decision},
        )

    def issue_machine_key(self, project_id: str, *, label: str = "") -> dict:
        return self.post(
            f"/api/projects/{project_id}/machine-keys",
            {"label": label},
        )

    def list_machine_keys(self, project_id: str) -> dict:
        return self.get(f"/api/projects/{project_id}/machine-keys")

    def revoke_machine_key(self, project_id: str, key_id: str) -> dict:
        return self.delete(
            f"/api/projects/{project_id}/machine-keys/"
            f"{urllib.parse.quote(key_id)}"
        )

    def upsert_session_intent(self, project_id: str, session_id: str, *,
                              text: Optional[str] = None,
                              attention_required: Optional[bool] = None,
                              working_target: Optional[dict] = None) -> dict:
        body: dict = {}
        if text is not None:
            body["text"] = text
        if attention_required is not None:
            body["attention_required"] = attention_required
        if working_target is not None:
            body["working_target"] = working_target
        return self.post(
            f"/api/projects/{project_id}/sessions/{urllib.parse.quote(session_id)}/intent",
            body,
        )

    def get_session(self, project_id: str, session_id: str) -> dict:
        listed = self.list_sessions(project_id)
        for s in listed:
            if s.get("session_id") == session_id:
                return s
        return {}
    def create_org(self, *, name: str) -> dict:
        return self.post("/api/orgs", {"name": name})

    def list_orgs(self) -> list:
        return self.get("/api/orgs")

    def get_org(self, org_id: str) -> dict:
        return self.get(f"/api/orgs/{urllib.parse.quote(org_id, safe='')}")

    def add_org_member(self, org_id: str, *, email: str,
                       role: str = "member") -> dict:
        return self.post(
            f"/api/orgs/{urllib.parse.quote(org_id, safe='')}/members",
            {"email": email, "role": role})

    def remove_org_member(self, org_id: str, *, target: str) -> dict:
        return self.delete(
            f"/api/orgs/{urllib.parse.quote(org_id, safe='')}/members/"
            f"{urllib.parse.quote(target, safe='')}")

    def delete_org(self, org_id: str) -> dict:
        return self.delete(
            f"/api/orgs/{urllib.parse.quote(org_id, safe='')}")

    def rehome_project(self, project_id: str, *, target_org_id: str) -> dict:
        return self.post(
            f"/api/projects/{urllib.parse.quote(project_id, safe='')}/rehome",
            {"org_id": target_org_id})

    def list_active_claims(self, project_id: str) -> list:
        return self.get(
            f"/api/projects/{urllib.parse.quote(project_id, safe='')}/active_claims"
        )

    def get_active_claim(self, project_id: str, claim_id: str) -> dict:
        return self.get(
            f"/api/projects/{urllib.parse.quote(project_id, safe='')}"
            f"/active_claims/{urllib.parse.quote(claim_id, safe='')}"
        )

    def save_active_claim(self, project_id: str, claim_id: str, payload: dict) -> dict:
        return self.post(
            f"/api/projects/{urllib.parse.quote(project_id, safe='')}"
            f"/active_claims/{urllib.parse.quote(claim_id, safe='')}",
            {"payload": payload},
        )

    def delete_active_claim(self, project_id: str, claim_id: str) -> dict:
        return self.delete(
            f"/api/projects/{urllib.parse.quote(project_id, safe='')}"
            f"/active_claims/{urllib.parse.quote(claim_id, safe='')}"
        )
