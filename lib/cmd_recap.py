#!/usr/bin/env python3
import json
import os
import sys
from typing import Optional

import date_window as _dw
import progress_window as _pw
from commands_shared import (
    load_project,
    _is_cloud_mode,
    _get_api_client,
)

DEFAULT_SINCE = "7d"


def _resolve_window() -> tuple:
    since = (os.environ.get("BEACON_SINCE", "") or "").strip()
    from_date = (os.environ.get("BEACON_FROM", "") or "").strip()
    to_date = (os.environ.get("BEACON_TO", "") or "").strip()

    if since and (from_date or to_date):
        print("Error: --since and --from/--to are mutually exclusive. "
              "Pass one period, not two.", file=sys.stderr)
        sys.exit(1)

    if bool(from_date) != bool(to_date):
        missing = "--from" if to_date else "--to"
        given = "--to" if to_date else "--from"
        print(f"Error: {given} needs {missing} as well — an explicit range has "
              f"two ends. For an open-ended period use --since "
              f"(e.g. --since 7d, --since this-month).", file=sys.stderr)
        sys.exit(1)

    if from_date and to_date:
        problem = _dw.validate_range(from_date, to_date)
        if problem:
            print(f"Error: {problem}", file=sys.stderr)
            sys.exit(1)
        return from_date, to_date, f"{from_date}..{to_date}"

    spec = since or DEFAULT_SINCE
    try:
        lo, hi = _dw.parse_since(spec)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    suffix = "" if since else "  (default)"
    label = f"{spec}{suffix}"
    return lo, hi, label


def _int_env(key: str, default: int) -> int:
    raw = (os.environ.get(key, "") or "").strip()
    flag = "--" + key.lower().replace("beacon_", "").replace("_", "-")
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        print(f"Error: {flag} must be an integer (got {raw!r})",
              file=sys.stderr)
        sys.exit(1)
    if value < 0:
        print(f"Error: {flag} must be 0 or more (got {value}). "
              f"0 means no cap.", file=sys.stderr)
        sys.exit(1)
    return value


_REMOTE_ERRORS = (RuntimeError, ConnectionError, TimeoutError, OSError,
                  ValueError)


def _decisions_for(client, project_id: str) -> Optional[list]:
    if client is None or not project_id:
        return None
    try:
        rows = client.list_decisions(project_id, limit=500)
    except _REMOTE_ERRORS:
        return None
    if isinstance(rows, dict):
        rows = rows.get("decisions") or []
    return rows if isinstance(rows, list) else None


def _documents_for(reader) -> Optional[list]:
    if reader is None:
        return None
    try:
        rows = reader()
    except _REMOTE_ERRORS + (ImportError,):
        return None
    return list(rows) if rows is not None else None


def _read_current_project() -> tuple:
    data = load_project()
    pid = data.get("project_id", "") or ""
    def _read_docs():
        import store as _store
        return _store.get_store().list_documents()

    documents = _documents_for(_read_docs)
    decisions = None
    if _is_cloud_mode():
        try:
            client, config = _get_api_client()
        except SystemExit:
            raise
        except _REMOTE_ERRORS:
            client, config = None, {}
        decisions = _decisions_for(client, pid or config.get("project_id", ""))
    return pid, data.get("name", "") or pid, data, documents, decisions


def _read_named_project(project_ref: str) -> tuple:
    if not _is_cloud_mode():
        print(f"Error: --project {project_ref} needs cloud mode "
              "(this project is local-only, so there is no other project to "
              "read). Run `beacon cloud status` to check.", file=sys.stderr)
        sys.exit(1)

    client, _config = _get_api_client()

    pid = project_ref
    try:
        import project_ref as _pr
        pid = _pr.resolve_project_ref(project_ref,
                                      db_or_lister=lambda: client.list_projects())
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except _REMOTE_ERRORS:
        pid = project_ref

    try:
        data = client.get_project(pid)
    except _REMOTE_ERRORS as exc:
        print(f"Error: cannot read project {pid}: {exc}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(data, dict) or not data:
        print(f"Error: project {pid} returned no data (not a member?)",
              file=sys.stderr)
        sys.exit(1)

    documents = _documents_for(lambda: client.list_documents(pid))
    return (pid, data.get("name", "") or pid, data, documents,
            _decisions_for(client, pid))


def cmd_recap_targets():
    lo, hi, label = _resolve_window()
    evidence_limit = _int_env("BEACON_EVIDENCE", 5)
    limit = _int_env("BEACON_LIMIT", 0)
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    project_ref = (os.environ.get("BEACON_RECAP_PROJECT", "") or "").strip()

    if project_ref:
        pid, name, data, documents, decisions = _read_named_project(project_ref)
    else:
        pid, name, data, documents, decisions = _read_current_project()

    result = _pw.derive(data, from_date=lo, to_date=hi,
                        documents=documents, decisions=decisions,
                        evidence_limit=evidence_limit)
    result["project_id"] = pid
    result["project_name"] = name
    result["window"]["spec"] = label
    if limit > 0:
        result["targets"] = result["targets"][:limit]

    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
        return

    _print_targets(result)


def _print_targets(result: dict) -> None:
    w = result["window"]
    header = f"{w['from']}..{w['to']} [{w.get('spec', '')}] — {result['project_name']}"
    print(header)
    if not result.get("moved"):
        print("  この期間に進んだ対象はありません。")
    elif not result["targets"]:
        print(f"  対象別に進んだものはありませんが、出荷の証跡が "
              f"{result['evidence_count']} 件あります")
    else:
        print(f"  進んだ対象 {result['target_count']} 件 / "
              f"証跡 {result['evidence_count']} 件")
    for t in result["targets"]:
        kinds = " / ".join(f"{k} {n}" for k, n in
                           sorted(t["evidence_by_kind"].items(),
                                  key=lambda kv: -kv[1]))
        print(f"  [{t['target_id']}] {t['label'][:70]}  ({t['status']})")
        print(f"      証跡 {t['evidence_count']} 件 ({kinds})  最新 {t['last_evidence_at']}")
        for ev in t["evidence"]:
            print(f"        · {ev['at'][:19]}  {ev['kind']:<8} "
                  f"{ev['id']:<8} {ev['summary'][:64]}")
    rows = (result.get("unattributed") or {}).get("evidence") or []
    if rows:
        print("  対象が特定できていない出荷:")
        for ev in rows:
            print(f"        · {ev['at'][:19]}  {ev['kind']:<8} "
                  f"{ev['id']:<22} {ev['summary'][:50]}")
    _print_caveats(result)


def _print_caveats(result: dict) -> None:
    unattr = result.get("unattributed") or {}
    if unattr.get("count"):
        by_kind = unattr.get("by_kind") or {}
        detail = (" (" + ", ".join(f"{k} {n}" for k, n in sorted(by_kind.items()))
                  + ")") if by_kind else ""
        print(f"  ※ どの対象の記録か分からない出荷: {unattr['count']} 件{detail}"
              " — プロジェクトは動いていますが、対象が特定できていません")

    und = result.get("undated") or {}
    if und.get("count"):
        by_kind = und.get("by_kind") or {}
        detail = (" (" + ", ".join(f"{k} {n}" for k, n in sorted(by_kind.items()))
                  + ")") if by_kind else ""
        print(f"  ※ 日付が無く期間で判定できなかった記録: {und['count']} 件{detail}")
    missing = result.get("sources_unavailable") or []
    if missing:
        print(f"  ※ 参照できなかった証跡の種類: {', '.join(missing)} "
              "(この種類の動きは上の件数に入っていません)")


def cmd_recap_projects():
    lo, hi, label = _resolve_window()
    limit = _int_env("BEACON_LIMIT", 0)
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not _is_cloud_mode():
        rows, scanned, source = _scan_local_only(lo, hi)
        result = _pw.aggregate(rows, from_date=lo, to_date=hi)
        result["projects_scanned"] = scanned
        result["source"] = source
    else:
        result, fallback_reason = _server_recap(lo, hi)
        if result is None:
            rows, scanned, source = _scan_owned_projects(lo, hi)
            result = _pw.aggregate(rows, from_date=lo, to_date=hi)
            result["projects_scanned"] = scanned
            result["source"] = source
            if fallback_reason:
                result["fallback_reason"] = fallback_reason
    result.setdefault("window", {"from": lo, "to": hi})
    result["window"]["spec"] = label
    if limit > 0:
        result["projects"] = result["projects"][:limit]

    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
        return

    _print_projects(result)


def _server_recap(lo: str, hi: str) -> tuple:
    try:
        client, _config = _get_api_client()
    except SystemExit:
        raise
    except _REMOTE_ERRORS as exc:
        return None, f"{type(exc).__name__}: {exc}"
    try:
        out = client.me_recap(from_date=lo, to_date=hi)
    except _REMOTE_ERRORS as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if not isinstance(out, dict) or "projects" not in out:
        return None, "server returned an unexpected shape"
    out.setdefault("source", "server")
    out.setdefault("projects_scanned", 0)
    out.setdefault("unavailable", [])
    return out, ""


def _scan_local_only(lo: str, hi: str) -> tuple:
    pid, name, data, documents, decisions = _read_current_project()
    result = _pw.derive(data, from_date=lo, to_date=hi,
                        documents=documents, decisions=decisions,
                        evidence_limit=0)
    return [{"project_id": pid, "name": name, "result": result}], 1, "local"


def _scan_owned_projects(lo: str, hi: str) -> tuple:
    client, _config = _get_api_client()
    try:
        listing = client.me_list_projects() or []
    except _REMOTE_ERRORS as exc:
        print(f"Error: cannot list your projects: {exc}", file=sys.stderr)
        sys.exit(1)

    rows = []
    for item in listing:
        pid = (item.get("id") or item.get("project_id") or "").strip()
        if not pid:
            continue
        name = item.get("name") or pid
        try:
            data = client.get_project(pid)
        except _REMOTE_ERRORS as exc:
            rows.append({"project_id": pid, "name": name, "error": exc})
            continue
        if not isinstance(data, dict) or not data:
            rows.append({"project_id": pid, "name": name,
                         "error": "empty project payload"})
            continue
        documents = _documents_for(lambda: client.list_documents(pid))
        rows.append({
            "project_id": pid, "name": name,
            "result": _pw.derive(data, from_date=lo, to_date=hi,
                                 documents=documents,
                                 decisions=_decisions_for(client, pid),
                                 evidence_limit=0),
        })
    return rows, len(rows), "cloud"


def _print_projects(result: dict) -> None:
    w = result["window"]
    scanned = result.get("projects_scanned", 0)
    print(f"{w['from']}..{w['to']} [{w.get('spec', '')}] — "
          f"動いたプロジェクト {result['project_count']} 件 / 調べた {scanned} 件")
    hidden = result["project_count"] - len(result["projects"])
    if hidden > 0:
        print(f"  ※ --limit により {hidden} 件は表示していません "
              "(件数は動いた全件です)")
    source = result.get("source", "")
    if source == "local":
        print("  ※ local mode: このプロジェクト 1 件しか読めません "
              "(横断には cloud mode が必要)")
    elif source == "cloud":
        why = f" (理由: {result['fallback_reason']})" \
            if result.get("fallback_reason") else ""
        print("  ※ サーバの横断クエリを使えなかったので 1 件ずつ読みました"
              f"{why}。結果は同じ導出で、違うのは往復回数だけです。")
    if not result["projects"]:
        print("  この期間に動いたプロジェクトはありません。")
    for p in result["projects"]:
        print(f"  [{p['project_id']}] {p['name']}")
        unattr_n = p.get("unattributed_count") or 0
        extra = f" (うち対象未特定の出荷 {unattr_n} 件)" if unattr_n else ""
        print(f"      対象 {p['target_count']} 件 / 証跡 {p['evidence_count']} 件"
              f"{extra}  最新 {p['last_evidence_at']}")
        for t in p["targets"][:3]:
            print(f"        · {t['target_id']} {t['label'][:56]} "
                  f"({t['evidence_count']})")
        if len(p["targets"]) > 3:
            print(f"        … 他 {len(p['targets']) - 3} 対象")
    bad = result.get("unavailable") or []
    if bad:
        print(f"  ⚠ 読めなかったプロジェクト {len(bad)} 件 "
              "(動いていないのではなく、判定できていません):")
        for b in bad:
            print(f"      - {b['project_id']} {b['name']}: {b['error']}")
    _print_caveats(result)
    if result["projects"]:
        print("  → 詳細: beacon recap targets --project <id> "
              f"--from {w['from']} --to {w['to']}")


__all__ = ["cmd_recap_targets", "cmd_recap_projects", "DEFAULT_SINCE"]
