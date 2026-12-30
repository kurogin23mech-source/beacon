from __future__ import annotations

import json
import os
import sqlite3
import sys
from typing import Any, Callable, Optional, Tuple

import v3_schema

_PK_META = "meta"
_PK_MILESTONE = "milestone"
_PK_ENTRY = "entry"
_META_SK = ""


def db_has_data(db_path: str) -> bool:
    if not os.path.exists(db_path):
        return False
    try:
        conn = sqlite3.connect(db_path)
        try:
            return conn.execute("SELECT 1 FROM kv LIMIT 1").fetchone() is not None
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def sqlite_db_path_for(project_file: str) -> str:
    if project_file.endswith(".json"):
        return project_file[:-len(".json")] + ".db"
    if project_file.endswith(".db"):
        return project_file
    return project_file + ".db"

_BUSY_TIMEOUT_MS = int(os.environ.get("BEACON_SQLITE_BUSY_TIMEOUT_MS", "30000"))


class SqliteStore:
    _save_baseline: dict[str, str] = {}

    def __init__(self, project_file: str, *, db_path: str | None = None):
        self._project_file = project_file
        self._db_path = db_path or sqlite_db_path_for(project_file)
        self._last_hash: str | None = None
        from store_local import LocalStore
        self._files = LocalStore(project_file)
        self._ensure_schema()

    @property
    def db_path(self) -> str:
        return self._db_path

    @property
    def project_file(self) -> str:
        return self._project_file

    def is_cloud(self) -> bool:
        return False

    def list_documents(self):
        return self._files.list_documents()

    def get_document(self, doc_id: str) -> dict:
        return self._files.get_document(doc_id)
    def create_org(self, **kwargs) -> dict:
        return self._files.create_org(**kwargs)

    def list_orgs(self, **kwargs) -> list:
        return self._files.list_orgs(**kwargs)

    def get_org(self, org_id: str) -> dict:
        return self._files.get_org(org_id)

    def add_org_member(self, org_id: str, **kwargs) -> dict:
        return self._files.add_org_member(org_id, **kwargs)

    def remove_org_member(self, org_id: str, **kwargs) -> dict:
        return self._files.remove_org_member(org_id, **kwargs)

    def delete_org(self, org_id: str) -> dict:
        return self._files.delete_org(org_id)

    def upsert_session_log(self, session_id: str, body: dict) -> bool:
        return self._files.upsert_session_log(session_id, body)

    def list_session_ids(self) -> list:
        return self._files.list_session_ids()

    def get_session_log(self, session_id: str):
        return self._files.get_session_log(session_id)

    def list_session_logs(self, limit: int = 0) -> list:
        return self._files.list_session_logs(limit=limit)

    def start_watching(self) -> None:
        self._files.start_watching()

    def stop_watching(self) -> None:
        self._files.stop_watching()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=_BUSY_TIMEOUT_MS / 1000.0,
                               isolation_level=None)
        conn.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _ensure_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS kv ("
                "  pk TEXT NOT NULL,"
                "  sk TEXT NOT NULL,"
                "  data TEXT NOT NULL,"
                "  PRIMARY KEY (pk, sk)"
                ")"
            )
            try:
                conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:
                pass
        finally:
            conn.close()

    @staticmethod
    def _rows_to_project(rows: list[tuple[str, str, str]]) -> dict:
        meta: dict = {}
        ms_rows: list[tuple[str, dict]] = []
        entry_rows: list[tuple[str, dict]] = []
        for pk, sk, data_json in rows:
            data = json.loads(data_json)
            if pk == _PK_META:
                meta = data
            elif pk == _PK_MILESTONE:
                ms_rows.append((sk, data))
            elif pk == _PK_ENTRY:
                entry_rows.append((sk, data))
        return v3_schema.assemble(meta, ms_rows, entry_rows)

    @staticmethod
    def _project_to_rows(data: dict) -> list[tuple[str, str, str]]:
        meta, ms_map, entry_map = v3_schema.decompose(data)
        rows: list[tuple[str, str, str]] = [
            (_PK_META, _META_SK, json.dumps(meta, ensure_ascii=False)),
        ]
        for ms_id, ms_data in ms_map.items():
            rows.append((_PK_MILESTONE, ms_id,
                         json.dumps(ms_data, ensure_ascii=False)))
        for sk, entry_data in entry_map.items():
            rows.append((_PK_ENTRY, sk,
                         json.dumps(entry_data, ensure_ascii=False)))
        return rows

    def _baseline_key(self) -> str:
        return os.path.abspath(self._db_path)

    def load_project(self) -> dict:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT pk, sk, data FROM kv").fetchall()
        finally:
            conn.close()
        data = self._rows_to_project(rows)
        SqliteStore._save_baseline[self._baseline_key()] = _hash_project(data)
        return data

    def populate_if_empty(self, data: dict) -> tuple[bool, Optional[dict]]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM kv LIMIT 1").fetchone() is not None:
                conn.execute("COMMIT")
                return False, None
            self._write_diff(conn, [], data)
            rows = conn.execute("SELECT pk, sk, data FROM kv").fetchall()
            restored = self._rows_to_project(rows)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        SqliteStore._save_baseline[self._baseline_key()] = _hash_project(data)
        return True, restored

    def apply(self, op: Callable[[dict], Tuple[dict, Any]], *,
              validate: bool = True) -> Any:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT pk, sk, data FROM kv").fetchall()
            data = self._rows_to_project(rows)

            new_data, result = op(data)

            if validate:
                import core
                core.validate_project(new_data)

            self._write_diff(conn, rows, new_data)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

        SqliteStore._save_baseline[self._baseline_key()] = _hash_project(new_data)
        self._write_mirror(new_data)
        return result

    def _write_mirror(self, data: dict) -> None:
        if not self._project_file.endswith(".json"):
            return
        import local_writer
        outcome = local_writer.write_mirror_if_changed(self._project_file, data)
        if outcome == local_writer.MIRROR_FAILED:
            print("[beacon] warning: could not refresh the project.json mirror "
                  f"({self._project_file}); the SQLite store is current but the "
                  "desktop app may show stale data until the next successful "
                  "write.", file=sys.stderr)

    def _write_diff(self, conn: sqlite3.Connection,
                    old_rows: list[tuple[str, str, str]], data: dict) -> None:
        upserts, deletes = diff_rows(old_rows, self._project_to_rows(data))
        if deletes:
            conn.executemany("DELETE FROM kv WHERE pk = ? AND sk = ?", deletes)
        if upserts:
            conn.executemany(
                "INSERT OR REPLACE INTO kv (pk, sk, data) VALUES (?, ?, ?)",
                upserts,
            )

    def save_project(self, data: dict, *, validate: bool = False) -> None:
        from store_api import ConflictError
        baseline = SqliteStore._save_baseline.get(self._baseline_key())

        def _overwrite(current: dict):
            if baseline is not None and _hash_project(current) != baseline:
                raise ConflictError(
                    "Local project store changed since it was read — aborting "
                    "to avoid overwriting another session's changes. Re-run the "
                    "command."
                )
            return data, None

        self.apply(_overwrite, validate=validate)

    def has_changed(self) -> bool:
        current = _hash_project(self.load_project())
        if self._last_hash is None or current != self._last_hash:
            self._last_hash = current
            return True
        return False

    def get_milestone(self, ms_id: str) -> dict:
        import core
        data = self.load_project()
        matches = core.find_milestones(data, ms_id)
        if not matches:
            raise ValueError(f"Milestone '{ms_id}' not found")
        ms = matches[0]
        entries = ms.get("entries", []) or []
        total, done = core.count_task_status(entries)
        return {**ms, "total_tasks": total, "done_tasks": done,
                "entries": core.entries_to_json(entries)}

    def _purge(self, purge_fn) -> dict:
        import core
        captured: dict = {}

        def op(data):
            captured["purged"] = purge_fn(data)
            captured["dup_report"] = core.find_duplicate_ids(data)
            return data, None

        self.apply(op, validate=False)
        return {
            "purged": captured["purged"],
            "still_dirty": any(captured["dup_report"].values()),
            "dup_report": captured["dup_report"],
        }

    def purge_entry(self, entry_id: str, *, reason: str,
                    index: int | None = None) -> dict:
        import core
        return self._purge(
            lambda data: core.entry_purge(data, entry_id, reason=reason, index=index))

    def purge_operation(self, op_id: str, *, reason: str,
                        index: int | None = None) -> dict:
        import core
        return self._purge(
            lambda data: core.operation_purge(data, op_id, reason=reason, index=index))

    def purge_milestone(self, ms_id: str, *, reason: str,
                        index: int | None = None) -> dict:
        import core
        return self._purge(
            lambda data: core.milestone_purge(data, ms_id, reason=reason, index=index))

    def rehome_project(self, project_id: str, *, target_org_id: str) -> dict:
        import org as org_mod
        import org_store
        if org_store.load_org(target_org_id) is None:
            raise ValueError(f"org '{target_org_id}' not found")
        captured: dict = {}

        def op(data):
            current_id = data.get("project_id") or data.get("id")
            if project_id and current_id and project_id != current_id:
                raise ValueError(
                    f"project '{project_id}' not found in this workspace "
                    f"(local mode manages only '{current_id}')")
            captured["previous"] = org_mod.rehome_project(data, target_org_id)
            captured["current"] = current_id
            return data, None

        self.apply(op, validate=True)
        return {
            "project_id": captured["current"],
            "org_id": target_org_id,
            "previous_org_id": captured["previous"],
        }


def diff_rows(
    old_rows: list[tuple[str, str, str]],
    new_rows: list[tuple[str, str, str]],
) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]]]:
    old = {(pk, sk): data for pk, sk, data in old_rows}
    new = {(pk, sk): data for pk, sk, data in new_rows}
    upserts = [
        (pk, sk, data)
        for (pk, sk), data in new.items()
        if old.get((pk, sk)) != data
    ]
    deletes = [key for key in old if key not in new]
    return upserts, deletes


def _hash_project(data: dict) -> str:
    import hashlib
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False)
    return hashlib.md5(canonical.encode("utf-8")).hexdigest()
