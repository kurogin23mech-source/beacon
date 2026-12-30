from __future__ import annotations

import hashlib
import json
import os

from _file_lock import lock_shared, unlock


def _read_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    header = text[4:end]
    body = text[end + 4:].lstrip("\n")
    meta: dict = {}
    for line in header.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        val = val.strip()
        if val:
            meta[key.strip()] = val
    return meta, body


class LocalStore:
    _save_baseline: dict[str, str] = {}

    def __init__(self, project_file: str):
        self._project_file = project_file
        self._last_hash: str | None = None

    @property
    def project_file(self) -> str:
        return self._project_file

    def _baseline_key(self) -> str:
        return os.path.abspath(self._project_file)

    def load_project(self) -> dict:
        with open(self._project_file, "r", encoding="utf-8") as f:
            lock_shared(f)
            data = json.load(f)
            unlock(f)
        h = self._file_hash()
        self._last_hash = h
        if h is not None:
            LocalStore._save_baseline[self._baseline_key()] = h
        return data

    def save_project(self, data: dict, *, validate: bool = False) -> None:
        import local_writer
        baseline = LocalStore._save_baseline.get(self._baseline_key())
        _, new_hash = local_writer.atomic_apply(
            self._project_file,
            lambda _current: (data, None),
            baseline=baseline,
            validate=validate,
        )
        self._last_hash = new_hash
        LocalStore._save_baseline[self._baseline_key()] = new_hash

    def apply(self, op, *, validate: bool = True):
        import local_writer
        result, new_hash = local_writer.atomic_apply(
            self._project_file, op, baseline=None, validate=validate)
        self._last_hash = new_hash
        LocalStore._save_baseline[self._baseline_key()] = new_hash
        return result

    def has_changed(self) -> bool:
        current = self._file_hash()
        if self._last_hash is None:
            self._last_hash = current
            return True
        if current != self._last_hash:
            self._last_hash = current
            return True
        return False

    def is_cloud(self) -> bool:
        return False

    def list_documents(self) -> list:
        import glob as g
        doc_dir = os.path.join(os.path.dirname(self._project_file), "documents")
        if not os.path.isdir(doc_dir):
            return []
        results = []
        for fpath in sorted(g.glob(os.path.join(doc_dir, "*.md"))):
            fname = os.path.basename(fpath)
            doc_id = fname[:-3]
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    raw = f.read()
            except (IOError, UnicodeDecodeError):
                continue
            meta, body = _read_frontmatter(raw)
            scope = meta.get("scope", "memo")
            title = doc_id
            for line in body.strip().splitlines():
                line = line.strip()
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
                if line:
                    break
            try:
                import datetime
                stat = os.stat(fpath)
                updated_at = datetime.datetime.fromtimestamp(stat.st_mtime).isoformat()
            except OSError:
                updated_at = ""
            entry = {
                "doc_id": doc_id,
                "title": title,
                "scope": scope,
                "updated_at": updated_at,
            }
            for k in ("format", "target", "milestone", "operation", "trek_id",
                      "status", "trashed_at", "trashed_by", "trash_reason"):
                if meta.get(k):
                    entry[k] = meta[k]
            results.append(entry)
        return results

    def get_document(self, doc_id: str) -> dict:
        doc_dir = os.path.join(os.path.dirname(self._project_file), "documents")
        fpath = os.path.join(doc_dir, f"{doc_id}.md")
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
        except (FileNotFoundError, IOError):
            return {}
        meta, body = _read_frontmatter(content)
        title = doc_id
        for line in body.strip().splitlines():
            line = line.strip()
            if line.startswith("# "):
                title = line[2:].strip()
                break
            if line:
                break
        try:
            import datetime
            stat = os.stat(fpath)
            updated_at = datetime.datetime.fromtimestamp(stat.st_mtime).isoformat()
        except OSError:
            updated_at = ""
        result = {
            "doc_id": doc_id,
            "title": title,
            "scope": meta.get("scope", "memo"),
            "content": content,
            "updated_at": updated_at,
        }
        for k in ("format", "milestone", "operation", "trek_id", "status",
                  "trashed_at", "trashed_by", "trash_reason"):
            if meta.get(k):
                result[k] = meta[k]
        return result
    def create_org(self, *, name: str, creator_user_id: str = "",
                   creator_email: str = "") -> dict:
        import datetime
        import org as org_mod
        import org_store
        if not creator_user_id:
            raise ValueError(
                "creator_user_id is required to create an org in local mode "
                "(= no auth token to resolve the owner from)")
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        doc = org_mod.new_org(
            name,
            creator_user_id=creator_user_id,
            creator_email=creator_email,
            now=now,
        )
        org_store.save_org(doc)
        return doc

    def list_orgs(self, *, user_id: str | None = None) -> list[dict]:
        import org_store
        return org_store.list_orgs(user_id=user_id)

    def get_org(self, org_id: str) -> dict:
        import org_store
        doc = org_store.load_org(org_id)
        if doc is None:
            raise ValueError(f"org '{org_id}' not found")
        return doc

    def add_org_member(self, org_id: str, *, email: str,
                       role: str = "member") -> dict:
        import datetime
        import org as org_mod
        import org_store
        if not email:
            raise ValueError("email is required to add an org member")
        if "@" not in email:
            raise ValueError("add-member takes an email address, not a user-id")
        org_mod.validate_invitable_role(role)
        org = org_store.load_org(org_id)
        if org is None:
            raise ValueError(f"org '{org_id}' not found")
        if org_mod.is_org_member(org, email):
            raise ValueError(
                f"{email} is already a member of {org_id} "
                "(role の変更は add-member ではなく別操作で行います)")
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        org_mod.add_org_member(org, email, role=role, email=email,
                               added_by=email, now=now)
        org_store.save_org(org)
        return org

    def remove_org_member(self, org_id: str, *, target: str) -> dict:
        import org as org_mod
        import org_store
        org = org_store.load_org(org_id)
        if org is None:
            raise ValueError(f"org '{org_id}' not found")
        member = org_mod.find_org_member(org, target)
        if not member:
            raise ValueError(f"org member '{target}' not found in {org_id}")
        org_mod.remove_org_member(org, member.get("user_id"))
        org_store.save_org(org)
        return org

    def delete_org(self, org_id: str) -> dict:
        import org as org_mod
        import org_store
        org = org_store.load_org(org_id)
        if org is None:
            raise ValueError(f"org '{org_id}' not found")
        org_mod.assert_org_deletable(org)
        org_store.delete_org(org_id)
        return {"org_id": org_id, "deleted": True}

    def rehome_project(self, project_id: str, *, target_org_id: str) -> dict:
        import org as org_mod
        import org_store
        if org_store.load_org(target_org_id) is None:
            raise ValueError(f"org '{target_org_id}' not found")
        data = self.load_project()
        current_id = data.get("project_id") or data.get("id")
        if project_id and current_id and project_id != current_id:
            raise ValueError(
                f"project '{project_id}' not found in this workspace "
                f"(local mode manages only '{current_id}')")
        previous = org_mod.rehome_project(data, target_org_id)
        self.save_project(data)
        return {
            "project_id": current_id,
            "org_id": target_org_id,
            "previous_org_id": previous,
        }

    def start_watching(self) -> None:
        pass

    def stop_watching(self) -> None:
        pass

    def purge_entry(self, entry_id: str, *,
                    reason: str, index: int | None = None) -> dict:
        import core
        data = self.load_project()
        purged = core.entry_purge(data, entry_id, reason=reason, index=index)
        dup_report = core.find_duplicate_ids(data)
        self.save_project(data)
        return {
            "purged": purged,
            "still_dirty": any(dup_report.values()),
            "dup_report": dup_report,
        }

    def purge_operation(self, op_id: str, *,
                        reason: str, index: int | None = None) -> dict:
        import core
        data = self.load_project()
        purged = core.operation_purge(data, op_id, reason=reason, index=index)
        dup_report = core.find_duplicate_ids(data)
        self.save_project(data)
        return {
            "purged": purged,
            "still_dirty": any(dup_report.values()),
            "dup_report": dup_report,
        }

    def upsert_session_log(self, session_id: str, body: dict) -> bool:
        return False

    def list_session_ids(self) -> list[str]:
        return []

    def get_session_log(self, session_id: str) -> dict | None:
        return None

    def list_session_logs(self, limit: int = 0) -> list[dict]:
        return []

    def purge_milestone(self, ms_id: str, *,
                        reason: str, index: int | None = None) -> dict:
        import core
        data = self.load_project()
        purged = core.milestone_purge(data, ms_id, reason=reason, index=index)
        dup_report = core.find_duplicate_ids(data)
        still_dirty = any(dup_report.values())
        self.save_project(data)
        return {
            "purged": purged,
            "still_dirty": still_dirty,
            "dup_report": dup_report,
        }

    def get_milestone(self, ms_id: str) -> dict:
        import core
        data = self.load_project()
        matches = core.find_milestones(data, ms_id)
        if not matches:
            raise ValueError(f"Milestone '{ms_id}' not found")
        ms = matches[0]
        entries = ms.get("entries", []) or []
        total, done = core.count_task_status(entries)
        return {
            **ms,
            "total_tasks": total,
            "done_tasks": done,
            "entries": core.entries_to_json(entries),
        }

    def _file_hash(self) -> str | None:
        try:
            with open(self._project_file, "rb") as f:
                return hashlib.md5(f.read()).hexdigest()
        except FileNotFoundError:
            return None
