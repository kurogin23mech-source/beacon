from __future__ import annotations

import os
from typing import Optional

try:
    import boto3
    from boto3.dynamodb.conditions import Attr, Key
except ImportError:
    boto3 = None
    Attr = Key = None


_RESOURCE = None


def _get_resource():
    global _RESOURCE
    if _RESOURCE is None:
        if boto3 is None:
            raise RuntimeError("boto3 is not installed (= DynamoDB backend cannot be used)")
        _RESOURCE = boto3.resource(
            "dynamodb",
            region_name=os.environ.get("AWS_REGION", "ap-northeast-1"),
            endpoint_url=os.environ.get("BEACON_DYNAMODB_ENDPOINT") or None,
        )
    return _RESOURCE


def _table(entity_name: str):
    return _get_resource().Table(TABLES[entity_name])


_SUBCOLLECTION_SK_NAMES = {
    "documents": "doc_id",
    "document_revisions": "revision_id",
    "changelog": "change_id",
    "notes": "note_id",
    "bus_events": "event_id",
    "bus_cursors": "cursor_id",
    "bus_nonces": "nonce",
    "bus_audit": "audit_id",
    "bus_event_approvals": "event_id",
    "machine_keys": "key_id",
    "operation_fires": "fire_key",
    "sessions": "session_id",
    "session_lookup": "lookup_key",
    "session_logs": "session_id",
    "operation_envelopes": "envelope_id",
    "retros": "week",
}


ENV = os.environ.get("BEACON_ENV", "dev")
TABLE_PREFIX = f"beacon-{ENV}"

TABLES = {
    "projects": f"{TABLE_PREFIX}-projects",
    "users": f"{TABLE_PREFIX}-users",
    "treks": f"{TABLE_PREFIX}-treks",
    "organizations": f"{TABLE_PREFIX}-organizations",
    "master_accounts": f"{TABLE_PREFIX}-master_accounts",
    "master_contacts": f"{TABLE_PREFIX}-master_contacts",
    "cli_pairing": f"{TABLE_PREFIX}-cli_pairing",
    "retros": f"{TABLE_PREFIX}-retros",
    "documents": f"{TABLE_PREFIX}-documents",
    "document_revisions": f"{TABLE_PREFIX}-document_revisions",
    "changelog": f"{TABLE_PREFIX}-changelog",
    "notes": f"{TABLE_PREFIX}-notes",
    "bus_events": f"{TABLE_PREFIX}-bus_events",
    "bus_cursors": f"{TABLE_PREFIX}-bus_cursors",
    "bus_nonces": f"{TABLE_PREFIX}-bus_nonces",
    "bus_audit": f"{TABLE_PREFIX}-bus_audit",
    "bus_event_approvals": f"{TABLE_PREFIX}-bus_event_approvals",
    "machine_keys": f"{TABLE_PREFIX}-machine_keys",
    "operation_fires": f"{TABLE_PREFIX}-operation_fires",
    "sessions": f"{TABLE_PREFIX}-sessions",
    "session_logs": f"{TABLE_PREFIX}-session_logs",
    "operation_envelopes": f"{TABLE_PREFIX}-operation_envelopes",
    "active_claims": f"{TABLE_PREFIX}-active_claims",
    "machines": f"{TABLE_PREFIX}-machines",
    "session_lookup": f"{TABLE_PREFIX}-session_lookup",
}


TABLE_KEY_SCHEMA: dict[str, tuple[str, str | None]] = {
    "projects": ("project_id", None),
    "users": ("user_id", None),
    "treks": ("trek_id", None),
    "master_accounts": ("master_account_id", None),
    "master_contacts": ("master_contact_id", None),
    "cli_pairing": ("code", None),
    "machines": ("user_id", "fingerprint_id"),
    "active_claims": ("project_id", "claim_id"),
    **{entity: ("project_id", sk) for entity, sk in _SUBCOLLECTION_SK_NAMES.items()},
}


def _not_implemented(fn_name: str) -> NotImplementedError:
    return NotImplementedError(
        f"{fn_name} not yet ported to DynamoDB. "
        f"See SPEC doc 'ms-64 SPEC: server/store.py DynamoDB backend (e-1544)' "
        f"for phase plan."
    )


def get_project(project_id: str) -> dict | None:
    resp = _table("projects").get_item(Key={"project_id": project_id})
    return resp.get("Item")


def save_project(project_id: str, data: dict) -> None:
    item = {**data, "project_id": project_id}
    _table("projects").put_item(Item=item)


def get_project_deadline_scope(project_id: str) -> dict | None:
    return get_project(project_id)


def save_deadline_reminder_marks(project_id: str, marks: list,
                                 now_iso: str) -> int:
    import deadline_marks
    return deadline_marks.save_marks_whole_doc(
        get_project(project_id), marks, now_iso,
        lambda doc: save_project(project_id, doc))


def list_projects(user_id: str | None = None,
                  include_archived: bool = False) -> list[dict]:
    items = _scan_all(_table("projects"))
    result = []
    for item in items:
        if not include_archived and item.get("archived"):
            continue
        if user_id:
            owner = item.get("owner")
            if not owner:
                continue
            members = [m.get("user_id") for m in item.get("members", [])]
            if owner != user_id and user_id not in members:
                continue
        result.append({
            "project_id": item.get("project_id", ""),
            "name": item.get("name", ""),
            "objective": item.get("objective", ""),
            "archived": item.get("archived", False),
        })
    return result


def list_all_projects() -> list[dict]:
    import occupation
    items = _scan_all(_table("projects"))
    return [
        {
            "project_id": item.get("project_id", ""),
            "name": item.get("name", ""),
            "owner": item.get("owner", ""),
            "member_count": len(item.get("members", [])),
            "milestone_count": len(item.get("milestones", [])),
            "target_count": occupation.project_target_count(item),
            "updated_at": item.get("updated_at", ""),
        }
        for item in items
    ]


def delete_project(project_id: str) -> bool:
    if get_project(project_id) is None:
        return False
    for entity, sk_name in _SUBCOLLECTION_SK_NAMES.items():
        table = _table(entity)
        items = _query_all(table, Key("project_id").eq(project_id))
        if not items:
            continue
        with table.batch_writer() as batch:
            for item in items:
                batch.delete_item(Key={
                    "project_id": project_id,
                    sk_name: item[sk_name],
                })
    _table("projects").delete_item(Key={"project_id": project_id})
    return True


def get_user(user_id: str) -> dict | None:
    resp = _table("users").get_item(Key={"user_id": user_id})
    return resp.get("Item")


def get_or_create_user(user_id: str, email: str) -> dict:
    import datetime
    existing = get_user(user_id)
    if existing:
        if existing.get("email") != email:
            _table("users").update_item(
                Key={"user_id": user_id},
                UpdateExpression="SET email = :e",
                ExpressionAttributeValues={":e": email},
            )
            existing["email"] = email
        return existing
    user_data = {
        "user_id": user_id,
        "email": email,
        "role": "user",
        "created_at": datetime.datetime.now().isoformat(),
    }
    _table("users").put_item(Item=user_data)
    return user_data


def list_users() -> list[dict]:
    return _scan_all(_table("users"))


def update_user(user_id: str, updates: dict) -> bool:
    if get_user(user_id) is None:
        return False
    if not updates:
        return True
    sets = []
    names = {}
    values = {}
    for i, (k, v) in enumerate(updates.items()):
        np = f"#k{i}"
        vp = f":v{i}"
        sets.append(f"{np} = {vp}")
        names[np] = k
        values[vp] = v
    _table("users").update_item(
        Key={"user_id": user_id},
        UpdateExpression="SET " + ", ".join(sets),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )
    return True


def delete_user(user_id: str) -> bool:
    if get_user(user_id) is None:
        return False
    _table("users").delete_item(Key={"user_id": user_id})
    return True


def find_user_by_email(email: str) -> tuple[str, dict] | None:
    items = _scan_all(_table("users"), filter_expression=Attr("email").eq(email))
    if not items:
        return None
    user = items[0]
    return user.get("user_id", ""), user


def _scan_all(table, filter_expression=None) -> list[dict]:
    kwargs = {}
    if filter_expression is not None:
        kwargs["FilterExpression"] = filter_expression
    items = []
    while True:
        resp = table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        last = resp.get("LastEvaluatedKey")
        if not last:
            return items
        kwargs["ExclusiveStartKey"] = last


def _query_all(table, key_condition) -> list[dict]:
    kwargs = {"KeyConditionExpression": key_condition}
    items = []
    while True:
        resp = table.query(**kwargs)
        items.extend(resp.get("Items", []))
        last = resp.get("LastEvaluatedKey")
        if not last:
            return items
        kwargs["ExclusiveStartKey"] = last


def list_retros(project_id: str) -> list[dict]:
    items = _query_all(_table("retros"), Key("project_id").eq(project_id))
    items.sort(key=lambda it: it.get("week", ""), reverse=True)
    return items


def get_retro(project_id: str, week: str) -> dict | None:
    resp = _table("retros").get_item(Key={"project_id": project_id, "week": week})
    return resp.get("Item")


def save_retro(project_id: str, week: str, content: str) -> None:
    import datetime
    _table("retros").put_item(Item={
        "project_id": project_id,
        "week": week,
        "content": content,
        "updated_at": datetime.datetime.now().isoformat(),
    })


def _extract_frontmatter_field(content: str, field: str, default: str = "") -> str:
    if not content.startswith("---"):
        return default
    end = content.find("\n---", 3)
    if end == -1:
        return default
    for line in content[4:end].split("\n"):
        line = line.strip()
        if line.startswith(f"{field}:"):
            return line.split(":", 1)[1].strip()
    return default


def _extract_scope(content: str) -> str:
    val = _extract_frontmatter_field(content, "scope", "memo")
    return val if val in ("core", "spec", "memo") else "memo"


def _generate_doc_id() -> str:
    import secrets
    import string
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(20))


def list_documents(project_id: str) -> list[dict]:
    items = _query_all(_table("documents"), Key("project_id").eq(project_id))
    result = []
    for data in items:
        if data.get("deleted"):
            continue
        milestone = data.get("milestone") or _extract_frontmatter_field(
            data.get("content", ""), "milestone"
        )
        operation = data.get("operation") or _extract_frontmatter_field(
            data.get("content", ""), "operation"
        )
        target = data.get("target") or _extract_frontmatter_field(
            data.get("content", ""), "target"
        )
        trek_id = data.get("trek_id") or _extract_frontmatter_field(
            data.get("content", ""), "trek_id"
        )
        entry = {
            "doc_id": data.get("doc_id", ""),
            "title": data.get("title", ""),
            "scope": data.get("scope", "memo"),
            "updated_at": data.get("updated_at", ""),
        }
        if milestone:
            entry["milestone"] = milestone
        if operation:
            entry["operation"] = operation
        if target:
            entry["target"] = target
        if trek_id:
            entry["trek_id"] = trek_id
        result.append(entry)
    result.sort(key=lambda e: e.get("updated_at", ""), reverse=True)
    return result


def get_document(project_id: str, doc_id: str) -> dict | None:
    resp = _table("documents").get_item(Key={"project_id": project_id, "doc_id": doc_id})
    return resp.get("Item")


def _last_revision_number(project_id: str, doc_id: str) -> int:
    items = _query_all(
        _table("document_revisions"),
        Key("project_id").eq(project_id) & Key("revision_id").begins_with(f"{doc_id}#"),
    )
    last = 0
    for it in items:
        try:
            r = int(it.get("rev", 0))
        except (TypeError, ValueError):
            continue
        if r > last:
            last = r
    return last


def save_document(project_id: str, doc_id: str, title: str, content: str,
                  scope: str | None = None, updated_by: str = "unknown") -> str:
    import datetime
    resolved_scope = scope if scope in ("core", "spec", "memo") else _extract_scope(content)
    milestone = _extract_frontmatter_field(content, "milestone")
    operation = _extract_frontmatter_field(content, "operation")
    trek_id = _extract_frontmatter_field(content, "trek_id")
    now_iso = datetime.datetime.now().isoformat()

    if not doc_id:
        doc_id = _generate_doc_id()

    data = {
        "project_id": project_id,
        "doc_id": doc_id,
        "title": title,
        "content": content,
        "scope": resolved_scope,
        "updated_at": now_iso,
        "updated_by": updated_by,
    }
    if milestone:
        data["milestone"] = milestone
    if operation:
        data["operation"] = operation
    if trek_id:
        data["trek_id"] = trek_id

    existing = get_document(project_id, doc_id)
    if existing:
        next_rev = _last_revision_number(project_id, doc_id) + 1
        _table("document_revisions").put_item(Item={
            "project_id": project_id,
            "revision_id": f"{doc_id}#{next_rev:06d}",
            "doc_id": doc_id,
            "rev": next_rev,
            "content": existing.get("content", ""),
            "title": existing.get("title", ""),
            "ts": existing.get("updated_at", ""),
            "saved_by": existing.get("updated_by", "unknown"),
        })

    _table("documents").put_item(Item=data)
    return doc_id


def list_document_revisions(project_id: str, doc_id: str) -> list:
    items = _query_all(
        _table("document_revisions"),
        Key("project_id").eq(project_id) & Key("revision_id").begins_with(f"{doc_id}#"),
    )
    items.sort(key=lambda it: it.get("rev", 0), reverse=True)
    return [{"rev": it.get("rev"), "ts": it.get("ts"), "saved_by": it.get("saved_by")}
            for it in items]


def get_document_revision(project_id: str, doc_id: str, rev: int) -> dict | None:
    resp = _table("document_revisions").get_item(Key={
        "project_id": project_id,
        "revision_id": f"{doc_id}#{int(rev):06d}",
    })
    it = resp.get("Item")
    if not it:
        return None
    return {
        "rev": it.get("rev"),
        "content": it.get("content", ""),
        "title": it.get("title", ""),
        "ts": it.get("ts"),
        "saved_by": it.get("saved_by"),
    }


def delete_document(project_id: str, doc_id: str, deleted_by: str = "unknown",
                    reason: str = "") -> bool:
    import datetime
    if get_document(project_id, doc_id) is None:
        return False
    set_parts = [
        "#deleted = :dt",
        "deleted_at = :dat",
        "deleted_by = :dby",
    ]
    remove_parts = ["restored_at", "restored_by", "restore_reason"]
    names = {"#deleted": "deleted"}
    values = {
        ":dt": True,
        ":dat": datetime.datetime.now().isoformat(),
        ":dby": deleted_by,
    }
    if reason:
        set_parts.append("trash_reason = :tr")
        values[":tr"] = reason
    else:
        remove_parts.append("trash_reason")
    update_expr = "SET " + ", ".join(set_parts) + " REMOVE " + ", ".join(remove_parts)
    _table("documents").update_item(
        Key={"project_id": project_id, "doc_id": doc_id},
        UpdateExpression=update_expr,
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )
    return True


def sweep_trashed_documents(project_id: str, *, days: int = 30,
                            dry_run: bool = False) -> list[str]:
    import datetime
    cutoff_iso = (datetime.datetime.now()
                  - datetime.timedelta(days=max(1, days))).isoformat()
    items = _query_all(
        _table("documents"),
        Key("project_id").eq(project_id),
    )
    purged: list[str] = []
    docs_table = _table("documents")
    revs_table = _table("document_revisions")
    for it in items:
        if not it.get("deleted"):
            continue
        deleted_at = it.get("deleted_at", "")
        if not deleted_at or deleted_at >= cutoff_iso:
            continue
        doc_id = it.get("doc_id", "")
        if not doc_id:
            continue
        purged.append(doc_id)
        if dry_run:
            continue
        rev_items = _query_all(
            revs_table,
            Key("project_id").eq(project_id) & Key("revision_id").begins_with(f"{doc_id}#"),
        )
        if rev_items:
            with revs_table.batch_writer() as batch:
                for rev in rev_items:
                    batch.delete_item(Key={
                        "project_id": project_id,
                        "revision_id": rev["revision_id"],
                    })
        docs_table.delete_item(Key={"project_id": project_id, "doc_id": doc_id})
    return purged


def list_active_claims(project_id: str) -> list[dict]:
    items = _query_all(_table("active_claims"), Key("project_id").eq(project_id))
    out: list[dict] = []
    for it in items:
        data = dict(it)
        data.setdefault("claim_id", data.pop("claim_id", "") or "")
        data.pop("project_id", None)
        out.append(data)
    out.sort(key=lambda r: r.get("issued_at") or "")
    return out


def get_active_claim(project_id: str, claim_id: str) -> dict | None:
    resp = _table("active_claims").get_item(
        Key={"project_id": project_id, "claim_id": claim_id},
    )
    item = resp.get("Item")
    if not item:
        return None
    data = dict(item)
    data.pop("project_id", None)
    data.setdefault("claim_id", claim_id)
    return data


def save_active_claim(project_id: str, claim_id: str, payload: dict) -> str:
    if not claim_id:
        raise ValueError("claim_id is required")
    if not isinstance(payload, dict):
        raise TypeError("payload must be a dict")
    item = {**payload, "project_id": project_id, "claim_id": claim_id}
    _table("active_claims").put_item(Item=item)
    return claim_id


def delete_active_claim(project_id: str, claim_id: str) -> bool:
    table = _table("active_claims")
    existing = table.get_item(
        Key={"project_id": project_id, "claim_id": claim_id},
    ).get("Item")
    if not existing:
        return False
    table.delete_item(Key={"project_id": project_id, "claim_id": claim_id})
    return True


def append_changelog(project_id: str, entry: dict) -> str:
    raise _not_implemented("append_changelog")


def list_changelog(project_id: str, *, since: str | None = None,
                   limit: int = 100) -> list[dict]:
    raise _not_implemented("list_changelog")


def add_note(project_id: str, note: dict) -> str:
    raise _not_implemented("add_note")


def list_notes(project_id: str) -> list[dict]:
    raise _not_implemented("list_notes")


def clear_notes(project_id: str) -> None:
    raise _not_implemented("clear_notes")


def _mint_timestamp_id() -> str:
    import secrets
    import string
    import time
    ms = int(time.time() * 1000)
    alphabet = string.ascii_letters + string.digits
    rand = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"{ms:013d}-{rand}"


def append_bus_event(project_id: str, data: dict) -> str:
    event_id = _mint_timestamp_id()
    item = {**data, "project_id": project_id, "event_id": event_id}
    _table("bus_events").put_item(Item=item)
    return event_id


def get_bus_cursor(project_id: str, recipient_id: str) -> dict:
    resp = _table("bus_cursors").get_item(
        Key={"project_id": project_id, "cursor_id": recipient_id}
    )
    item = resp.get("Item")
    if not item:
        return {}
    return {k: v for k, v in item.items() if k not in ("project_id", "cursor_id")}


def advance_bus_cursor(project_id: str, recipient_id: str,
                       last_seen_at: str) -> dict:
    import datetime
    table = _table("bus_cursors")
    existing_resp = table.get_item(
        Key={"project_id": project_id, "cursor_id": recipient_id}
    )
    existing = existing_resp.get("Item") or {}
    existing_seen = existing.get("last_seen_at", "")
    if existing_seen and last_seen_at <= existing_seen:
        return {k: v for k, v in existing.items() if k not in ("project_id", "cursor_id")}
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    table.update_item(
        Key={"project_id": project_id, "cursor_id": recipient_id},
        UpdateExpression="SET last_seen_at = :ls, updated_at = :ua",
        ExpressionAttributeValues={":ls": last_seen_at, ":ua": now},
    )
    return {"last_seen_at": last_seen_at, "updated_at": now}


def check_and_record_bus_nonce(project_id: str, nonce: str,
                               expires_at: str) -> bool:
    import datetime
    table = _table("bus_nonces")
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    try:
        table.put_item(
            Item={
                "project_id": project_id,
                "nonce": nonce,
                "expires_at": expires_at,
                "recorded_at": now,
            },
            ConditionExpression="attribute_not_exists(#n)",
            ExpressionAttributeNames={"#n": "nonce"},
        )
        return True
    except Exception as e:
        if e.__class__.__name__ == "ConditionalCheckFailedException":
            return False
        if hasattr(e, "response") and isinstance(getattr(e, "response", None), dict):
            code = e.response.get("Error", {}).get("Code", "")
            if code == "ConditionalCheckFailedException":
                return False
        raise


def set_bus_event_receipt(project_id: str, event_id: str, stage: str,
                          recipient_session_id: str) -> dict | None:
    import datetime
    if stage not in ("delivered", "opened"):
        raise ValueError(f"set_bus_event_receipt: invalid stage {stage!r}")
    ts_field = f"{stage}_at"
    by_field = f"{stage}_by"
    table = _table("bus_events")

    existing = table.get_item(
        Key={"project_id": project_id, "event_id": event_id}
    ).get("Item")
    if not existing:
        return None

    existing_ts = existing.get(ts_field)
    if existing_ts:
        return {
            "event_id": event_id,
            "stage": stage,
            "timestamp": existing_ts,
            "by": existing.get(by_field, ""),
            "already_set": True,
        }
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    try:
        table.update_item(
            Key={"project_id": project_id, "event_id": event_id},
            UpdateExpression="SET #ts = :ts, #by = :by",
            ConditionExpression="attribute_not_exists(#ts)",
            ExpressionAttributeNames={"#ts": ts_field, "#by": by_field},
            ExpressionAttributeValues={":ts": now, ":by": recipient_session_id},
        )
    except Exception as e:
        if (e.__class__.__name__ == "ConditionalCheckFailedException"
                or (hasattr(e, "response")
                    and isinstance(getattr(e, "response", None), dict)
                    and e.response.get("Error", {}).get("Code", "") == "ConditionalCheckFailedException")):
            cur = table.get_item(
                Key={"project_id": project_id, "event_id": event_id}
            ).get("Item") or {}
            return {
                "event_id": event_id,
                "stage": stage,
                "timestamp": cur.get(ts_field, ""),
                "by": cur.get(by_field, ""),
                "already_set": True,
            }
        raise
    return {
        "event_id": event_id,
        "stage": stage,
        "timestamp": now,
        "by": recipient_session_id,
        "already_set": False,
    }


def find_bus_event(project_id: str, event_id: str) -> dict | None:
    resp = _table("bus_events").get_item(
        Key={"project_id": project_id, "event_id": event_id}
    )
    return resp.get("Item")


def append_bus_audit(project_id: str, record: dict) -> str:
    audit_id = _mint_timestamp_id()
    _table("bus_audit").put_item(
        Item={**record, "project_id": project_id, "audit_id": audit_id}
    )
    return audit_id


def list_bus_audit(project_id: str, *, since: str = "",
                   limit: int = 100) -> list[dict]:
    kwargs = {"KeyConditionExpression": Key("project_id").eq(project_id)}
    if since:
        kwargs["FilterExpression"] = Attr("received_at").gt(since)
    items = []
    while True:
        resp = _table("bus_audit").query(**kwargs)
        items.extend(resp.get("Items", []))
        last = resp.get("LastEvaluatedKey")
        if not last:
            break
        kwargs["ExclusiveStartKey"] = last
    items.sort(key=lambda it: it.get("received_at", ""))
    if limit:
        items = items[:limit]
    return items


def list_bus_events(project_id: str, since: str = "", channel: str = "",
                    limit: int = 100) -> list[dict]:
    kwargs = {"KeyConditionExpression": Key("project_id").eq(project_id)}
    filters = []
    values = {}
    names = {}
    if since:
        filters.append("created_at > :since")
        values[":since"] = since
    if channel:
        filters.append("#chan = :chan")
        names["#chan"] = "channel"
        values[":chan"] = channel
    if filters:
        kwargs["FilterExpression"] = " AND ".join(filters)
        if values:
            kwargs["ExpressionAttributeValues"] = values
        if names:
            kwargs["ExpressionAttributeNames"] = names
    fetch_cap = (limit * 5) if (limit and channel) else (limit or 0)
    items: list[dict] = []
    while True:
        resp = _table("bus_events").query(**kwargs)
        items.extend(resp.get("Items", []))
        last = resp.get("LastEvaluatedKey")
        if not last:
            break
        if fetch_cap and len(items) >= fetch_cap:
            break
        kwargs["ExclusiveStartKey"] = last
    items.sort(key=lambda it: it.get("created_at", ""))
    if limit:
        items = items[:limit]
    return items


_BUS_EVENT_APPROVAL_STATUSES = ("pending", "approved", "denied", "auto")


def get_bus_event_approval(project_id: str, event_id: str) -> dict | None:
    resp = _table("bus_event_approvals").get_item(
        Key={"project_id": project_id, "event_id": event_id}
    )
    item = resp.get("Item")
    if not item:
        return None
    return {k: v for k, v in item.items() if k != "project_id"}


def put_bus_event_approval(project_id: str, event_id: str, *,
                           approval_status: str,
                           sender_user_id: str,
                           receiver_user_id: str,
                           decision_by: str | None = None,
                           decision_at: str | None = None) -> dict:
    if approval_status not in _BUS_EVENT_APPROVAL_STATUSES:
        raise ValueError(
            f"put_bus_event_approval: invalid approval_status "
            f"{approval_status!r} (allowed: {_BUS_EVENT_APPROVAL_STATUSES})"
        )
    table = _table("bus_event_approvals")
    existing = table.get_item(
        Key={"project_id": project_id, "event_id": event_id}
    ).get("Item") or {}
    now = _now_iso_utc()
    created_at = existing.get("created_at") or now
    item = {
        "project_id": project_id,
        "event_id": event_id,
        "approval_status": approval_status,
        "decision_by": decision_by,
        "decision_at": decision_at,
        "created_at": created_at,
        "sender_user_id": sender_user_id,
        "receiver_user_id": receiver_user_id,
    }
    table.put_item(Item=item)
    return {k: v for k, v in item.items() if k != "project_id"}


def list_pending_approvals(project_id: str, *,
                           receiver_user_id: str | None = None,
                           limit: int = 100) -> list[dict]:
    kwargs = {
        "KeyConditionExpression": Key("project_id").eq(project_id),
        "FilterExpression": Attr("approval_status").eq("pending"),
    }
    fetch_cap = (limit * 5) if (limit and receiver_user_id) else (limit or 0)
    items: list[dict] = []
    while True:
        resp = _table("bus_event_approvals").query(**kwargs)
        items.extend(resp.get("Items", []))
        last = resp.get("LastEvaluatedKey")
        if not last:
            break
        if fetch_cap and len(items) >= fetch_cap:
            break
        kwargs["ExclusiveStartKey"] = last
    items.sort(key=lambda it: it.get("created_at", ""))
    rows = [{k: v for k, v in it.items() if k != "project_id"} for it in items]
    if receiver_user_id:
        rows = [r for r in rows if r.get("receiver_user_id") == receiver_user_id]
    if limit:
        rows = rows[:limit]
    return rows


def list_decided_approvals(project_id: str, *, limit: int = 50) -> list[dict]:
    kwargs = {
        "KeyConditionExpression": Key("project_id").eq(project_id),
        "FilterExpression": (
            Attr("approval_status").eq("approved")
            | Attr("approval_status").eq("denied")
        ),
    }
    items: list[dict] = []
    fetch_cap = (limit * 2) if limit else 0
    while True:
        resp = _table("bus_event_approvals").query(**kwargs)
        items.extend(resp.get("Items", []))
        last = resp.get("LastEvaluatedKey")
        if not last:
            break
        if fetch_cap and len(items) >= fetch_cap:
            break
        kwargs["ExclusiveStartKey"] = last
    rows = [{k: v for k, v in it.items() if k != "project_id"} for it in items]
    def _sort_key(r: dict) -> str:
        return r.get("decision_at") or r.get("created_at") or ""
    rows.sort(key=_sort_key, reverse=True)
    if limit:
        rows = rows[:limit]
    return rows


def save_machine_key(project_id: str, record: dict) -> dict:
    item = {**record, "project_id": project_id}
    _table("machine_keys").put_item(Item=item)
    return record


def get_machine_key(project_id: str, key_id: str) -> dict | None:
    resp = _table("machine_keys").get_item(
        Key={"project_id": project_id, "key_id": key_id}
    )
    item = resp.get("Item")
    if not item:
        return None
    return dict(item)


def list_machine_keys(project_id: str) -> list[dict]:
    items: list[dict] = []
    kwargs: dict = {"KeyConditionExpression": Key("project_id").eq(project_id)}
    while True:
        resp = _table("machine_keys").query(**kwargs)
        items.extend(resp.get("Items", []))
        last = resp.get("LastEvaluatedKey")
        if not last:
            break
        kwargs["ExclusiveStartKey"] = last
    rows = [dict(it) for it in items]
    rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return rows


def revoke_machine_key(project_id: str, key_id: str,
                       revoked_at: str) -> dict | None:
    table = _table("machine_keys")
    item = table.get_item(
        Key={"project_id": project_id, "key_id": key_id}
    ).get("Item")
    if not item:
        return None
    if item.get("revoked_at"):
        return dict(item)
    item["revoked_at"] = revoked_at
    table.put_item(Item=item)
    return dict(item)


def claim_operation_fire_if_new(project_id: str, op_id: str, period: str,
                                session_id: str) -> dict:
    fire_key = f"{op_id}_{period}"
    table = _table("operation_fires")
    now = _now_iso_utc()
    try:
        table.put_item(
            Item={
                "project_id": project_id,
                "fire_key": fire_key,
                "op_id": op_id,
                "period": period,
                "session_id": session_id,
                "claimed_at": now,
            },
            ConditionExpression="attribute_not_exists(fire_key)",
        )
        return {"claimed": True, "claimed_by": session_id, "claimed_at": now}
    except Exception as e:
        is_conflict = e.__class__.__name__ == "ConditionalCheckFailedException"
        if not is_conflict and hasattr(e, "response") and isinstance(
                getattr(e, "response", None), dict):
            is_conflict = e.response.get("Error", {}).get("Code", "") == \
                "ConditionalCheckFailedException"
        if not is_conflict:
            raise
        existing = table.get_item(
            Key={"project_id": project_id, "fire_key": fire_key}
        ).get("Item") or {}
        return {
            "claimed": False,
            "claimed_by": existing.get("session_id", ""),
            "claimed_at": existing.get("claimed_at", ""),
        }


def _now_iso_utc() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def _build_set_update(data: dict) -> tuple[str, dict, dict]:
    sets = []
    names = {}
    values = {}
    for i, (k, v) in enumerate(data.items()):
        np = f"#k{i}"
        vp = f":v{i}"
        sets.append(f"{np} = {vp}")
        names[np] = k
        values[vp] = v
    return ("SET " + ", ".join(sets), names, values)


def upsert_session(project_id: str, session_id: str, data: dict) -> None:
    if not data:
        return
    expr, names, values = _build_set_update(data)
    _table("sessions").update_item(
        Key={"project_id": project_id, "session_id": session_id},
        UpdateExpression=expr,
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


def stamp_session_actor_email(project_id: str, session_id: str,
                              email: str) -> None:
    if not email:
        return
    try:
        _table("sessions").update_item(
            Key={"project_id": project_id, "session_id": session_id},
            UpdateExpression="SET #actor.#email = :e",
            ExpressionAttributeNames={"#actor": "actor", "#email": "email"},
            ExpressionAttributeValues={":e": email},
        )
    except Exception:
        _table("sessions").update_item(
            Key={"project_id": project_id, "session_id": session_id},
            UpdateExpression="SET #actor = :a",
            ExpressionAttributeNames={"#actor": "actor"},
            ExpressionAttributeValues={":a": {"email": email}},
        )


def list_sessions(project_id: str) -> list[dict]:
    items = _query_all(_table("sessions"), Key("project_id").eq(project_id))
    items.sort(key=lambda it: it.get("last_active", ""), reverse=True)
    return [{**it, "session_id": it.get("session_id", "")} for it in items]


def _safe_doc_id(s: str) -> str:
    import hashlib
    if not s:
        return "_empty"
    if "/" in s or len(s) > 200:
        return "h-" + hashlib.sha256(s.encode("utf-8")).hexdigest()[:32]
    return s


def get_or_mint_machine(user_id: str, fingerprint: str, *,
                        hostname: str = "", agent: str = "") -> tuple[str, bool]:
    import secrets
    if not user_id or not fingerprint:
        raise ValueError("user_id and fingerprint are required")

    fingerprint_id = _safe_doc_id(fingerprint)
    table = _table("machines")
    now = _now_iso_utc()

    existing = table.get_item(
        Key={"user_id": user_id, "fingerprint_id": fingerprint_id}
    ).get("Item")
    if existing:
        table.update_item(
            Key={"user_id": user_id, "fingerprint_id": fingerprint_id},
            UpdateExpression="SET last_seen_at = :ls",
            ExpressionAttributeValues={":ls": now},
        )
        return existing.get("machine_id", ""), False

    machine_id = f"mc-{secrets.token_hex(8)}"
    table.put_item(Item={
        "user_id": user_id,
        "fingerprint_id": fingerprint_id,
        "machine_id": machine_id,
        "fingerprint": fingerprint,
        "hostname": hostname or fingerprint,
        "agent": agent,
        "created_at": now,
        "last_seen_at": now,
    })
    return machine_id, True


def get_or_mint_session_by_tuple(project_id: str, machine_id: str,
                                 parent_pid: int, *, user_id: str,
                                 cwd: str = "",
                                 metadata: dict | None = None) -> dict:
    import secrets
    import time

    if not project_id or not machine_id or not isinstance(parent_pid, int):
        raise ValueError("project_id, machine_id, parent_pid are required")

    lookup_key = _safe_doc_id(f"{machine_id}_{parent_pid}")
    sessions_table = _table("sessions")
    lookup_table = _table("session_lookup")
    now = _now_iso_utc()

    existing_lookup = lookup_table.get_item(
        Key={"project_id": project_id, "lookup_key": lookup_key}
    ).get("Item")
    if existing_lookup:
        sid = existing_lookup.get("session_id", "")
        if sid:
            heartbeat_data = {
                "last_heartbeat_at": now,
                "machine_id": machine_id,
                "parent_pid": parent_pid,
                "cwd": cwd,
            }
            if metadata:
                heartbeat_data.update(metadata)
            expr, names, values = _build_set_update(heartbeat_data)
            sessions_table.update_item(
                Key={"project_id": project_id, "session_id": sid},
                UpdateExpression=expr,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
            existing_session = sessions_table.get_item(
                Key={"project_id": project_id, "session_id": sid}
            ).get("Item") or {}
            return {
                "session_id": sid,
                "minted": False,
                "last_heartbeat_at": now,
                "created_at": existing_session.get("created_at", ""),
            }

    epoch_ms = int(time.time() * 1000)
    prefix = machine_id[3:11] if machine_id.startswith("mc-") else machine_id[:8]
    new_sid = f"sv-{prefix}-{epoch_ms}-{secrets.token_hex(4)}"

    session_data = {
        "project_id": project_id,
        "session_id": new_sid,
        "user_id": user_id,
        "machine_id": machine_id,
        "parent_pid": parent_pid,
        "cwd": cwd,
        "created_at": now,
        "last_heartbeat_at": now,
        "last_active": now,
        "source": "server_minted",
    }
    if metadata:
        session_data.update(metadata)
    sessions_table.put_item(Item=session_data)
    lookup_table.put_item(Item={
        "project_id": project_id,
        "lookup_key": lookup_key,
        "session_id": new_sid,
        "machine_id": machine_id,
        "parent_pid": parent_pid,
        "created_at": now,
    })
    return {
        "session_id": new_sid,
        "minted": True,
        "last_heartbeat_at": now,
        "created_at": now,
    }


def list_user_machines(user_id: str) -> list[dict]:
    return _query_all(_table("machines"), Key("user_id").eq(user_id))


def upsert_session_log(project_id: str, session_id: str, data: dict) -> None:
    if not data:
        return
    expr, names, values = _build_set_update(data)
    _table("session_logs").update_item(
        Key={"project_id": project_id, "session_id": session_id},
        UpdateExpression=expr,
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


def list_session_logs(project_id: str,
                      limit: int | None = None) -> list[dict]:
    items = _query_all(_table("session_logs"), Key("project_id").eq(project_id))
    items.sort(key=lambda it: it.get("last_aggregated_at", ""), reverse=True)
    if limit:
        items = items[:limit]
    return items


def get_session_log(project_id: str, session_id: str) -> dict | None:
    resp = _table("session_logs").get_item(
        Key={"project_id": project_id, "session_id": session_id}
    )
    return resp.get("Item")


def get_active_operation_envelope(project_id: str,
                                  op_id: str) -> dict | None:
    items = _query_all(
        _table("operation_envelopes"),
        Key("project_id").eq(project_id),
    )
    actives = [it for it in items
               if it.get("op_id") == op_id and it.get("status") == "active"]
    if not actives:
        return None
    if len(actives) > 1:
        actives.sort(key=lambda d: d.get("created_at", ""), reverse=True)
    return actives[0]


def issue_operation_envelope(project_id: str, op_id: str, spec_doc_id: str,
                             spec_revision_id: str, envelope_dict: dict,
                             approved_actions: list[str],
                             created_by: str) -> dict:
    nonce = envelope_dict.get("nonce")
    if not nonce:
        raise ValueError("envelope_dict missing nonce")
    now = _now_iso_utc()
    table = _table("operation_envelopes")

    items = _query_all(table, Key("project_id").eq(project_id))
    for it in items:
        if it.get("op_id") == op_id and it.get("status") == "active":
            table.update_item(
                Key={"project_id": project_id,
                     "envelope_id": it.get("envelope_id", "")},
                UpdateExpression=(
                    "SET #status = :revoked, revoked_at = :ra, "
                    "revoked_by = :rb, revoke_reason = :rr"
                ),
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":revoked": "revoked",
                    ":ra": now,
                    ":rb": created_by,
                    ":rr": "superseded by new approve",
                },
            )

    new_doc = {
        "project_id": project_id,
        "envelope_id": nonce,
        "op_id": op_id,
        "spec_doc_id": spec_doc_id,
        "spec_revision_id": spec_revision_id,
        "envelope": envelope_dict,
        "approved_actions": list(approved_actions),
        "status": "active",
        "created_at": now,
        "created_by": created_by,
        "revoked_at": None,
        "revoked_by": None,
        "revoke_reason": None,
    }
    table.put_item(Item=new_doc)
    return new_doc


def revoke_operation_envelope(project_id: str, envelope_id: str,
                              revoked_by: str, reason: str) -> dict | None:
    table = _table("operation_envelopes")
    existing = table.get_item(
        Key={"project_id": project_id, "envelope_id": envelope_id}
    ).get("Item")
    if not existing:
        return None
    if existing.get("status") == "revoked":
        return existing
    now = _now_iso_utc()
    table.update_item(
        Key={"project_id": project_id, "envelope_id": envelope_id},
        UpdateExpression=(
            "SET #status = :revoked, revoked_at = :ra, "
            "revoked_by = :rb, revoke_reason = :rr"
        ),
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":revoked": "revoked",
            ":ra": now,
            ":rb": revoked_by,
            ":rr": reason,
        },
    )
    existing.update({
        "status": "revoked",
        "revoked_at": now,
        "revoked_by": revoked_by,
        "revoke_reason": reason,
    })
    return existing


def list_operation_envelopes(project_id: str, op_id: str | None = None,
                             status: str | None = None) -> list[dict]:
    items = _query_all(
        _table("operation_envelopes"),
        Key("project_id").eq(project_id),
    )
    if op_id:
        items = [it for it in items if it.get("op_id") == op_id]
    if status:
        items = [it for it in items if it.get("status") == status]
    items.sort(key=lambda d: d.get("created_at", ""), reverse=True)
    return items


def get_operation_envelope(project_id: str,
                           envelope_id: str) -> dict | None:
    resp = _table("operation_envelopes").get_item(
        Key={"project_id": project_id, "envelope_id": envelope_id}
    )
    return resp.get("Item")


def get_trek(trek_id: str) -> dict | None:
    resp = _table("treks").get_item(Key={"trek_id": trek_id})
    return resp.get("Item")
def list_treks(actor_id: str | None = None, *,
               status: str | None = None,
               include_archived: bool = False) -> list[dict]:
    items = _scan_all(_table("treks"))
    result: list[dict] = []
    for item in items:
        if not include_archived and item.get("status") == "archived":
            continue
        if status and item.get("status") != status:
            continue
        if actor_id:
            creator = (item.get("creator_actor") or {}).get("user_id")
            members = [m.get("user_id")
                       for m in item.get("members", []) or []]
            if creator != actor_id and actor_id not in members:
                continue
        result.append(item)
    result.sort(key=lambda t: (t.get("created_at", ""), t.get("trek_id", "")),
                reverse=True)
    return result
def get_org(org_id: str) -> dict | None:
    resp = _table("organizations").get_item(Key={"org_id": org_id})
    return resp.get("Item")


def save_org(org_id: str, data: dict) -> None:
    item = {**data, "org_id": org_id}
    _table("organizations").put_item(Item=item)


def list_orgs_for_user(user_id: str | None = None) -> list[dict]:
    items = _scan_all(_table("organizations"))
    result: list[dict] = []
    for item in items:
        if user_id:
            members = [m.get("user_id") for m in item.get("members", []) or []]
            if user_id not in members:
                continue
        result.append(item)
    result.sort(key=lambda o: (o.get("created_at", ""), o.get("org_id", "")),
                reverse=True)
    return result


def delete_org(org_id: str) -> bool:
    if get_org(org_id) is None:
        return False
    _table("organizations").delete_item(Key={"org_id": org_id})
    return True


_MASTER_KEY_ATTR = {
    "master_accounts": "master_account_id",
    "master_contacts": "master_contact_id",
    "cli_pairing": "code",
}


def master_get(entity: str, pk: str) -> dict | None:
    key_attr = _MASTER_KEY_ATTR[entity]
    resp = _table(entity).get_item(Key={key_attr: pk})
    return resp.get("Item")


def master_put(entity: str, pk: str, data: dict) -> None:
    key_attr = _MASTER_KEY_ATTR[entity]
    _table(entity).put_item(Item={**data, key_attr: pk})


def master_scan(entity: str) -> list[dict]:
    return _scan_all(_table(entity))


_TREK_LOGS_FALLBACK: dict[str, list[dict]] = {}


def _mint_trek_log_id() -> str:
    import secrets as _secrets
    return f"log-{_secrets.token_hex(8)}"
def list_trek_logs(trek_id: str, *, limit: int = 100,
                   since: str = "") -> list[dict]:
    rows = list(_TREK_LOGS_FALLBACK.get(trek_id) or [])
    if since:
        rows = [r for r in rows if (r.get("created_at") or "") > since]
    rows.sort(key=lambda r: (r.get("created_at", ""), r.get("log_id", "")))
    if limit and limit > 0:
        rows = rows[:limit]
    return rows


_DECISION_EVENTS_FALLBACK: dict[str, list[dict]] = {}


def _mint_decision_event_id() -> str:
    import secrets as _secrets
    return f"dec-{_secrets.token_hex(8)}"


def append_decision_event(project_id: str, data: dict) -> str:
    try:
        from decision_event import assert_no_outcome
        assert_no_outcome(data or {})
    except ImportError:
        pass
    try:
        from decision_event import completion_dedup_key, find_duplicate_completion
    except ImportError:
        completion_dedup_key = find_duplicate_completion = None
    if completion_dedup_key is not None and \
            completion_dedup_key(data or {}) is not None:
        _dup = find_duplicate_completion((_DECISION_EVENTS_FALLBACK.get(project_id) or []), data or {})
        if _dup:
            return str(_dup.get("decision_id") or "")
    payload = dict(data or {})
    decision_id = payload.get("decision_id") or _mint_decision_event_id()
    payload["decision_id"] = decision_id
    payload.setdefault("created_at", _now_iso_utc())
    _DECISION_EVENTS_FALLBACK.setdefault(project_id, []).append(payload)
    return decision_id


def list_decision_events(project_id: str, *, kind: str = "", limit: int = 100,
                         since: str = "", session: str = "",
                         target: str = "", exclude_kinds=None) -> list[dict]:
    from decision_event import window_decision_events
    return window_decision_events(
        _DECISION_EVENTS_FALLBACK.get(project_id) or [],
        kind=kind, limit=limit, since=since, session=session, target=target,
        exclude_kinds=exclude_kinds)
