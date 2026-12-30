#!/usr/bin/env python3
import json
import urllib.parse
import os
import sys

from typing import Optional

import core
import work_model
import occupation

from commands_shared import (
    DEFAULT_SCOPE,
    VALID_SCOPES,
    load_project,
    save_project,
    verify_cloud_write_persisted,
    get_store,
    _is_cloud_mode,
    _get_api_client,
    _get_docs_dir,
    _parse_frontmatter,
    _append_changelog,
    _refuse_if_bus_origin,
    _resolve_content_input,
    _actor_str,
    _sales_skill_nudge,
    _add_frontmatter,
    _doc_slug,
    _now_iso,
    _split_frontmatter_raw,
    _validate_link_target_exists,
    _load_table_model,
    _write_table_model,
    _persist_table_doc,
)


def cmd_doc_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    scope_filter = os.environ.get("BEACON_SCOPE", "")
    ms_filter = os.environ.get("BEACON_MS", "")
    op_filter = os.environ.get("BEACON_OP", "")
    trek_filter = os.environ.get("BEACON_TREK_ID", "")
    target_filter = (os.environ.get("BEACON_TARGET", "")
                     or os.environ.get("BEACON_ACCOUNT", "")
                     or os.environ.get("BEACON_OPPORTUNITY", ""))
    include_trashed = os.environ.get("BEACON_INCLUDE_TRASHED", "") == "1"

    docs = get_store().list_documents()
    if not include_trashed:
        docs = [d for d in docs if d.get("status") != "cancelled"]

    if scope_filter:
        docs = [d for d in docs if d.get("scope") == scope_filter]
    if ms_filter:
        docs = [d for d in docs if d.get("milestone") == ms_filter]
    if op_filter:
        docs = [d for d in docs if d.get("operation") == op_filter]
    if trek_filter:
        docs = [d for d in docs if d.get("trek_id") == trek_filter]
    if target_filter:
        if target_filter == "root":
            import root_target
            child_ids = root_target.child_target_ids(load_project())
            docs = [d for d in docs
                    if root_target.doc_rolls_up_to_root(d, child_ids)]
        else:
            docs = [d for d in docs if work_model.doc_target(d) == target_filter]

    if json_mode:
        print(json.dumps(docs, ensure_ascii=False))
    else:
        if not docs:
            print("No documents.")
            return
        scope_icons = {"core": "*", "spec": "+", "memo": "-", "retro": "~", "report": "!"}
        for doc in docs:
            icon = scope_icons.get(doc.get("scope", "memo"), "?")
            print(f"  {icon} [{doc.get('scope', 'memo')}] {doc['doc_id']}: {doc['title']}")


EXIT_DOC_NOT_FOUND = 3


def cmd_doc_show():
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not doc_id:
        print("Error: doc_id required")
        sys.exit(1)

    doc = get_store().get_document(doc_id)
    if not doc:
        print(f"Document not found: {doc_id}")
        sys.exit(EXIT_DOC_NOT_FOUND)

    if json_mode:
        print(json.dumps(doc, ensure_ascii=False))
    else:
        print(doc.get("content", ""))


def _refuse_trek_write(verb: str, trek_id: str) -> None:
    print(
        f"Error: --trek is no longer accepted by `beacon doc {verb}` "
        "(ms-185 e-7069).\n"
        f"  You passed: {trek_id}\n"
        "  Why: there is no longer any way to create or verify a trek id, "
        "so a new tag could not be checked against anything — it would be "
        "stamped into this doc's `trek_id` and `target` frontmatter as an "
        "unverifiable reference.\n"
        "  Still available: `beacon doc list --trek <id>` reads the docs "
        "that were already tagged (existing records stay readable).\n"
        "  Instead, link this doc to a live Target: --ms <ms-id> / "
        "--op <op-id> / --target <id>.",
        file=sys.stderr,
    )
    sys.exit(2)


def cmd_doc_add():
    title = os.environ.get("BEACON_TITLE", "")
    content = os.environ.get("BEACON_CONTENT", "")
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    scope = os.environ.get("BEACON_SCOPE", DEFAULT_SCOPE)
    milestone = os.environ.get("BEACON_MS", "")
    operation = os.environ.get("BEACON_OP", "")
    trek_id = os.environ.get("BEACON_TREK_ID", "")
    if trek_id.strip():
        _refuse_trek_write("add", trek_id.strip())
    account = os.environ.get("BEACON_ACCOUNT", "")
    opportunity = os.environ.get("BEACON_OPPORTUNITY", "")
    target = (os.environ.get("BEACON_TARGET", "") or account or opportunity
              or milestone or operation or trek_id)
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if account:
        _sales_skill_nudge("顧客ドキュメント (dossier)", "/beacon-sales-dossier",
                           "面談やり取りごとの知見を見出しに振り分けて資産化できます")

    if not title:
        print("Error: title required")
        sys.exit(1)

    if scope not in VALID_SCOPES:
        print(f"Error: scope must be one of {VALID_SCOPES}")
        sys.exit(1)

    if _refuse_if_bus_origin(
        "doc_add",
        {"title": title[:80], "scope": scope, "doc_id": doc_id},
    ):
        sys.exit(1)

    if scope == "core":
        milestone = milestone or None

    if target:
        _validate_link_target_exists(target)

    data = load_project()
    if scope != "core":
        try:
            if not target:
                core.resolve_recordable_milestone(data, "")
            elif work_model.target_kind(target) == "milestone":
                occupation.resolve_target(data, target)
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)

    content = _resolve_content_input(content)

    if not content:
        print("Error: content required (pass via BEACON_CONTENT or stdin)")
        sys.exit(1)

    force = os.environ.get("BEACON_FORCE", "") == "1"
    try:
        existing = get_store().list_documents()
        dupes = [d for d in existing
                 if d.get("title") == title and d.get("scope") == scope]
    except Exception:
        dupes = []
    if dupes and not force:
        existing_id = dupes[0].get("doc_id", "?")
        if json_mode:
            print(json.dumps({"error": "duplicate",
                              "existing_doc_id": existing_id,
                              "title": title, "scope": scope}, ensure_ascii=False))
        else:
            print(f"Error: 同じ title+scope の document が既に存在します "
                  f"({existing_id} [{scope}])。重複を作らないため中止しました。"
                  f"既存を更新するなら `beacon doc update {existing_id} ...`、別物なら "
                  f"title を変えてください。意図的に重複を作る場合のみ --force を付けます。",
                  file=sys.stderr)
        sys.exit(1)
    if dupes and force:
        print(f"Warning: --force 指定のため同 title+scope の重複 "
              f"({dupes[0].get('doc_id', '?')}) を許して作成します。", file=sys.stderr)

    content = _add_frontmatter(content, scope, milestone or "", operation or "",
                               trek_id or "", target=target or "")

    if _is_cloud_mode():
        client, config = _get_api_client()
        if doc_id:
            result = client.update_document(config["project_id"], doc_id, title, content)
        else:
            result = client.create_document(config["project_id"], title, content)
        doc_id = result["doc_id"]
        verify_cloud_write_persisted(
            lambda docs: any(d.get("doc_id") == doc_id for d in docs),
            what=f"document {doc_id} [{scope}] ({title})",
            reader=lambda: get_store().list_documents())
    else:
        docs_dir = _get_docs_dir()
        os.makedirs(docs_dir, exist_ok=True)
        if not doc_id:
            doc_id = _doc_slug(title)
        fpath = os.path.join(docs_dir, f"{doc_id}.md")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(content)

    today = _now_iso()
    if scope != "core":
        rec = occupation.record_target_entry(
            data, target or "", description=f"doc add: {title} ({scope})",
            source="auto", date=today, revision_id=doc_id or "")
        if rec.get("recorded"):
            save_project(data)

    if json_mode:
        print(json.dumps({"doc_id": doc_id, "title": title, "scope": scope}, ensure_ascii=False))
    else:
        print(f"Saved: {doc_id} [{scope}] ({title})")


def cmd_doc_update():
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    content = os.environ.get("BEACON_CONTENT", "")
    title = os.environ.get("BEACON_TITLE", "")
    scope = os.environ.get("BEACON_SCOPE", "")
    milestone = os.environ.get("BEACON_MS", "")
    trek_id = os.environ.get("BEACON_TREK_ID", "")
    if trek_id.strip():
        _refuse_trek_write("update", trek_id.strip())
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    ms_explicit = os.environ.get("BEACON_MS_SET", "") == "1"
    op_explicit = os.environ.get("BEACON_OP_SET", "") == "1"
    target_explicit = os.environ.get("BEACON_TARGET_SET", "") == "1"

    if not doc_id:
        print("Error: doc_id required")
        sys.exit(1)

    if _refuse_if_bus_origin(
        "doc_update",
        {"doc_id": doc_id, "title": title[:80], "scope": scope},
    ):
        sys.exit(1)

    content = _resolve_content_input(content)
    user_provided_content = bool(content)

    existing = get_store().get_document(doc_id)
    if not existing:
        print(f"Document not found: {doc_id}")
        sys.exit(1)

    import table_doc
    if user_provided_content and table_doc.is_table_content(existing.get("content", "")):
        print(f"Error: doc {doc_id} は table-doc です。行の変更は次を使ってください:\n"
              f"  beacon doc table add-row/set-cell/rm-row {doc_id}\n"
              f"  (doc update --content は型検査と履歴を迂回するため拒否しました)\n"
              f"  紐づけ/タイトル/スコープの変更は --content なしで可能です。",
              file=sys.stderr)
        sys.exit(1)

    operation = os.environ.get("BEACON_OP", "")
    account = os.environ.get("BEACON_ACCOUNT", "")
    opportunity = os.environ.get("BEACON_OPPORTUNITY", "")
    target_in = os.environ.get("BEACON_TARGET", "") or account or opportunity
    detach_target = (target_explicit and not target_in and not ms_explicit
                     and not op_explicit and not trek_id
                     and not account and not opportunity)
    if not title:
        title = existing.get("title", "")
    if not scope:
        scope = existing.get("scope", DEFAULT_SCOPE)

    if detach_target:
        milestone = ""
        operation = ""
    elif ms_explicit and not op_explicit:
        operation = ""
    elif op_explicit and not ms_explicit:
        milestone = ""
    else:
        if not milestone:
            milestone = existing.get("milestone", "")
        if not operation:
            operation = existing.get("operation", "")

    if not trek_id:
        trek_id = existing.get("trek_id", "")
    if not content:
        content = existing.get("content", "")

    import work_model
    if detach_target:
        target = ""
    else:
        target = (target_in or milestone or operation or trek_id
                  or existing.get("target", ""))
    if target_in:
        _validate_link_target_exists(target_in)

    content = _add_frontmatter(
        content, scope, milestone, operation, trek_id,
        drop_milestone=(op_explicit and not ms_explicit) or detach_target,
        drop_operation=(ms_explicit and not op_explicit) or detach_target,
        target=target or "",
        drop_target=detach_target,
    )

    if _is_cloud_mode():
        client, config = _get_api_client()
        client.update_document(config["project_id"], doc_id, title, content)
    else:
        docs_dir = _get_docs_dir()
        fpath = os.path.join(docs_dir, f"{doc_id}.md")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(content)

    data = load_project()
    today = _now_iso()
    rec = {"recorded": False}
    if scope != "core" and not detach_target:
        rec = occupation.record_target_entry(
            data, target or "", description=f"doc update: {title} ({scope})",
            source="auto", date=today, revision_id=doc_id or "")
    if rec.get("recorded"):
        save_project(data)

    if json_mode:
        print(json.dumps({"doc_id": doc_id, "title": title, "scope": scope}, ensure_ascii=False))
    else:
        print(f"Updated: {doc_id} [{scope}] ({title})")


def cmd_doc_table_create():
    import table_doc
    import table_type
    title = os.environ.get("BEACON_TITLE", "")
    columns_raw = os.environ.get("BEACON_COLUMNS", "")
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    scope = os.environ.get("BEACON_SCOPE", "") or DEFAULT_SCOPE
    milestone = os.environ.get("BEACON_MS", "")
    operation = os.environ.get("BEACON_OP", "")
    trek_id = ""
    target = (os.environ.get("BEACON_TARGET", "") or milestone or operation)
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not title:
        print("Error: title required", file=sys.stderr)
        sys.exit(1)
    if scope not in VALID_SCOPES:
        print(f"Error: scope must be one of {VALID_SCOPES}", file=sys.stderr)
        sys.exit(1)
    if not columns_raw:
        print("Error: --columns '<json>' required (例: '[{\"key\":\"name\",\"type\":\"text\"}]')",
              file=sys.stderr)
        sys.exit(1)
    try:
        columns = json.loads(columns_raw)
    except (ValueError, TypeError) as exc:
        print(f"Error: --columns が不正な JSON です: {exc}", file=sys.stderr)
        sys.exit(1)

    if _refuse_if_bus_origin("doc_table_create",
                             {"title": title[:80], "scope": scope}):
        sys.exit(1)

    try:
        doc_id, model = _persist_table_doc(
            title=title, columns=columns, scope=scope, milestone=milestone,
            operation=operation, trek_id=trek_id, target=target, doc_id=doc_id)
    except table_doc.TableDocError as exc:
        print(f"Error: 列定義が不正です: {exc}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps({"doc_id": doc_id, "title": title, "scope": scope,
                          "format": table_doc.TABLE_FORMAT,
                          "columns": model.get("columns", [])},
                         ensure_ascii=False))
    else:
        print(f"Created table: {doc_id} [{scope}] ({title}) "
              f"columns={', '.join(table_doc.column_keys(model))}")


def cmd_doc_table_add_row():
    import table_doc
    import table_type
    table_type.install()
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    cells_raw = os.environ.get("BEACON_CELLS", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not doc_id:
        print("Error: doc-id required", file=sys.stderr)
        sys.exit(1)
    if _refuse_if_bus_origin("doc_table_add_row", {"doc_id": doc_id}):
        sys.exit(1)
    try:
        cells = json.loads(cells_raw) if cells_raw else {}
    except (ValueError, TypeError) as exc:
        print(f"Error: --cells が不正な JSON です: {exc}", file=sys.stderr)
        sys.exit(1)

    content, title, model = _load_table_model(doc_id)
    try:
        row_id = table_doc.add_row(model, cells, actor=_actor_str(), at=_now_iso())
    except table_doc.TableDocError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    _write_table_model(doc_id, title, content, model)

    if json_mode:
        print(json.dumps({"doc_id": doc_id, "row_id": row_id}, ensure_ascii=False))
    else:
        print(f"Added row {row_id} to {doc_id}")


def cmd_doc_table_set_cell():
    import table_doc
    import table_type
    table_type.install()
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    row_id = os.environ.get("BEACON_ROW_ID", "")
    col_key = os.environ.get("BEACON_COL_KEY", "")
    value = os.environ.get("BEACON_VALUE", "")
    value_set = os.environ.get("BEACON_VALUE_SET", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not (doc_id and row_id and col_key):
        print("Error: doc-id, row-id, col-key すべて必須です", file=sys.stderr)
        sys.exit(1)
    if not value_set:
        print("Error: <value> が必要です (空にする場合は明示的に --value \"\" を渡す)",
              file=sys.stderr)
        sys.exit(1)
    if _refuse_if_bus_origin("doc_table_set_cell",
                             {"doc_id": doc_id, "row_id": row_id}):
        sys.exit(1)

    content, title, model = _load_table_model(doc_id)
    try:
        table_doc.set_cell(model, row_id, col_key, value,
                           actor=_actor_str(), at=_now_iso())
    except table_doc.TableDocError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    _write_table_model(doc_id, title, content, model)

    last = table_doc.get_row(model, row_id).get("history", [])[-1]
    if json_mode:
        print(json.dumps({"doc_id": doc_id, "row_id": row_id, "key": col_key,
                          "old_value": last.get("old"), "new_value": last.get("new")},
                         ensure_ascii=False))
    else:
        print(f"Set {row_id}.{col_key} in {doc_id}")


def cmd_doc_table_rm_row():
    import table_doc
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    row_id = os.environ.get("BEACON_ROW_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not (doc_id and row_id):
        print("Error: doc-id と row-id が必須です", file=sys.stderr)
        sys.exit(1)
    if _refuse_if_bus_origin("doc_table_rm_row",
                             {"doc_id": doc_id, "row_id": row_id}):
        sys.exit(1)

    content, title, model = _load_table_model(doc_id)
    try:
        table_doc.rm_row(model, row_id, actor=_actor_str(), at=_now_iso())
    except table_doc.TableDocError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    _write_table_model(doc_id, title, content, model)

    if json_mode:
        print(json.dumps({"doc_id": doc_id, "row_id": row_id, "removed": True},
                         ensure_ascii=False))
    else:
        print(f"Removed row {row_id} from {doc_id}")


def cmd_doc_table_show():
    import table_doc
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not doc_id:
        print("Error: doc-id required", file=sys.stderr)
        sys.exit(1)
    _content, title, model = _load_table_model(doc_id)
    if json_mode:
        active = table_doc.active_rows(model)
        all_rows = model.get("rows", [])
        print(json.dumps({
            "doc_id": doc_id, "title": title,
            "columns": model.get("columns", []),
            "rows": active,
            "removed_count": len(all_rows) - len(active),
        }, ensure_ascii=False))
    else:
        print(f"# {title}\n")
        print(table_doc.render_table(model))


def cmd_doc_history():
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    if not doc_id:
        print("Error: doc ID required")
        sys.exit(1)
    client, config = _get_api_client()
    project_id = config["project_id"]
    try:
        revs = client.get(f"/api/projects/{project_id}/documents/{urllib.parse.quote(doc_id, safe='')}/revisions")
    except RuntimeError as e:
        print(f"Error: {e}")
        sys.exit(1)
    if not revs:
        print(f"No revisions found for '{doc_id}'")
        return
    for r in revs:
        print(f"  rev-{r['rev']}  {r['ts'][:10]}  {r.get('saved_by', '?')}")


def _rewrite_doc_frontmatter(fpath: str, *,
                              updates: Optional[dict] = None,
                              removes: Optional[list] = None) -> None:
    with open(fpath, "r", encoding="utf-8") as f:
        content = f.read()
    meta, body = _parse_frontmatter(content)
    if removes:
        for k in removes:
            meta.pop(k, None)
    if updates:
        meta.update({k: str(v) for k, v in updates.items()})
    lines = ["---"]
    for k, v in meta.items():
        if isinstance(v, list):
            quoted = ", ".join(f'"{item}"' for item in v)
            lines.append(f"{k}: [{quoted}]")
        else:
            lines.append(f"{k}: {v}")
    lines.append("---")
    lines.append("")
    new_content = "\n".join(lines) + body
    with open(fpath, "w", encoding="utf-8") as f:
        f.write(new_content)


def cmd_doc_restore():
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    rev = os.environ.get("BEACON_REV", "")
    if not doc_id:
        print("Error: doc_id required", file=sys.stderr)
        sys.exit(1)
    if not rev:
        print("Usage: beacon doc restore <doc-id> --rev <N>", file=sys.stderr)
        sys.exit(1)
    _doc_restore_revision(doc_id, rev)


def _doc_restore_revision(doc_id: str, rev: str) -> None:
    client, config = _get_api_client()
    project_id = config["project_id"]
    try:
        rev_data = client.get(f"/api/projects/{project_id}/documents/{urllib.parse.quote(doc_id, safe='')}/revisions/{rev}")
    except RuntimeError as e:
        print(f"Error: {e}")
        sys.exit(1)
    try:
        client.put_document(project_id, doc_id, rev_data["title"], rev_data["content"])
    except RuntimeError as e:
        print(f"Error restoring: {e}")
        sys.exit(1)
    print(f"Restored '{doc_id}' to rev-{rev}")


def cmd_doc_delete():
    doc_id = os.environ.get("BEACON_DOC_ID", "")
    reason = os.environ.get("BEACON_REASON", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not doc_id:
        print("Error: doc_id required")
        sys.exit(1)

    if _is_cloud_mode():
        client, config = _get_api_client()
        try:
            client.delete_document(config["project_id"], doc_id, reason=reason)
        except Exception as e:
            print(f"Error: {e}")
            sys.exit(1)
        if json_mode:
            print(json.dumps(
                {"doc_id": doc_id, "status": "cancelled"},
                ensure_ascii=False,
            ))
        else:
            print(f"Trashed: {doc_id}")
            if reason:
                print(f"  Reason: {reason}")
        return

    docs_dir = _get_docs_dir()
    fpath = os.path.join(docs_dir, f"{doc_id}.md")
    if not os.path.exists(fpath):
        print(f"Document not found: {doc_id}")
        sys.exit(1)

    with open(fpath, "r", encoding="utf-8") as f:
        content = f.read()
    meta, _ = _parse_frontmatter(content)
    if meta.get("status") == "cancelled":
        print(f"Document {doc_id} is already in trash.")
        sys.exit(1)

    now_iso = _now_iso()
    actor = core._get_actor()
    updates = {"status": "cancelled", "trashed_at": now_iso, "trashed_by": actor}
    if reason:
        updates["trash_reason"] = reason
    _rewrite_doc_frontmatter(
        fpath,
        updates=updates,
        removes=["restored_at", "restored_by", "restore_reason"],
    )
    _append_changelog({"op": "doc_delete", "doc_id": doc_id, "reason": reason})

    if json_mode:
        print(json.dumps(
            {"doc_id": doc_id, "status": "cancelled", "trashed_at": now_iso},
            ensure_ascii=False,
        ))
    else:
        print(f"Trashed: {doc_id}")
        if reason:
            print(f"  Reason: {reason}")


def cmd_doc_image_upload():
    local_path = os.environ.get("BEACON_DOC_IMAGE_PATH", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not local_path:
        print("Error: image file path required (set BEACON_DOC_IMAGE_PATH or pass path as argument)")
        sys.exit(1)
    if not os.path.exists(local_path):
        print(f"Error: file not found: {local_path}")
        sys.exit(1)

    if not get_store().is_cloud():
        print("Error: image upload requires cloud mode "
              "(run 'beacon cloud upload-initial' first)")
        sys.exit(1)

    client, config = _get_api_client()
    try:
        result = client.upload_document_image(config["project_id"], local_path)
    except RuntimeError as e:
        print(f"Error: {e}")
        sys.exit(1)
    except ConnectionError as e:
        print(f"Network error: {e}")
        sys.exit(1)

    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result.get("markdown", ""))
        size_kb = result.get("size", 0) / 1024
        sys.stderr.write(
            f"Uploaded: {result.get('content_type', '?')}, "
            f"{size_kb:.1f} KiB\n"
            f"URL: {result.get('url', '')}\n"
        )
