from __future__ import annotations

import os
from typing import Protocol, runtime_checkable


@runtime_checkable
class Store(Protocol):
    def load_project(self) -> dict:
        ...

    def save_project(self, data: dict) -> None:
        ...

    def apply(self, op, *, validate: bool = True):
        ...

    def has_changed(self) -> bool:
        ...

    def is_cloud(self) -> bool:
        ...

    def start_watching(self) -> None:
        ...

    def stop_watching(self) -> None:
        ...

    def get_milestone(self, ms_id: str) -> dict:
        ...

    def purge_entry(self, entry_id: str, *,
                    reason: str, index: int | None = None) -> dict:
        ...

    def purge_operation(self, op_id: str, *,
                        reason: str, index: int | None = None) -> dict:
        ...

    def upsert_session_log(self, session_id: str, body: dict) -> bool:
        ...

    def list_session_ids(self) -> list[str]:
        ...

    def get_session_log(self, session_id: str) -> dict | None:
        ...

    def list_session_logs(self, limit: int = 0) -> list[dict]:
        ...

    def list_documents(self) -> list[dict]:
        ...

    def get_document(self, doc_id: str) -> dict:
        ...
    def create_org(self, *, name: str, creator_user_id: str = "",
                   creator_email: str = "") -> dict:
        ...

    def list_orgs(self, *, user_id: str | None = None) -> list[dict]:
        ...

    def get_org(self, org_id: str) -> dict:
        ...

    def add_org_member(self, org_id: str, *, email: str,
                       role: str = "member") -> dict:
        ...

    def remove_org_member(self, org_id: str, *, target: str) -> dict:
        ...

    def delete_org(self, org_id: str) -> dict:
        ...

    def rehome_project(self, project_id: str, *, target_org_id: str) -> dict:
        ...

    def purge_milestone(self, ms_id: str, *,
                        reason: str, index: int | None = None) -> dict:
        ...


def get_store(project_file: str | None = None) -> Store:
    if project_file is None:
        project_file = os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")

    beacon_dir = os.path.dirname(project_file) or ".beacon"
    cloud_config = os.path.join(beacon_dir, "cloud.json")

    cloud_mode = (
        os.environ.get("BEACON_CLOUD") == "1"
        or os.path.exists(cloud_config)
    )

    if cloud_mode and os.path.exists(cloud_config):
        import json
        with open(cloud_config, "r", encoding="utf-8") as f:
            cloud_data = json.load(f)
        project_id = cloud_data.get("project_id")
        if not project_id:
            raise ValueError("cloud.json must contain 'project_id'")
        try:
            import profile as _profile
            api_url = _profile.resolve_active_profile().api_url
        except Exception:
            api_url = cloud_data.get("api_url") or "https://beacon-ai.dev"
        from store_api import StoreApi

        def _token_provider():
            from auth import load_credentials
            creds = load_credentials()
            if not creds:
                return ""
            if isinstance(creds, dict):
                return creds.get("token", "")
            return (creds.id_token or creds.token) if creds else ""

        return StoreApi(
            api_url, project_id, _token_provider,
            mirror_path=project_file,
        )

    if os.environ.get("BEACON_LOCAL_BACKEND", "sqlite").lower() == "json":
        from store_local import LocalStore
        return LocalStore(project_file)

    from store_sqlite import SqliteStore, sqlite_db_path_for, db_has_data
    db_path = sqlite_db_path_for(project_file)
    if not db_has_data(db_path) and os.path.exists(project_file):
        import store_migrate
        report = store_migrate.migrate_json_to_sqlite(project_file, db_path)
        if report.get("migrated") and not report.get("verified"):
            issues = (report.get("verification") or {}).get("issues")
            raise RuntimeError(
                f"SQLite migration verification failed for {project_file}: "
                f"{issues}. The JSON file was left untouched; inspect and "
                f"re-run (or set BEACON_LOCAL_BACKEND=json to stay on JSON)."
            )
    return SqliteStore(project_file, db_path=db_path)
