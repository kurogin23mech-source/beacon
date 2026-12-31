#!/usr/bin/env python3
import json
import os
import subprocess
import sys

import core
import cloud_run_port
import git_read_port
import git_write_port
import occupation
from store import get_store
from commands_shared import (
    load_project,
    save_project,
    _get_triggers_dir,
    _project_id_for_ops,
    _application_map_applies,
)

def _fire_map_reconcile_trigger() -> None:
    if not _application_map_applies():
        return
    try:
        doc = get_store().get_document("application-map")
    except Exception:
        return
    if not doc:
        return
    try:
        triggers_dir = _get_triggers_dir()
        os.makedirs(triggers_dir, exist_ok=True)
        import datetime
        now_iso = datetime.datetime.now().isoformat()
        trigger_data = {
            "name": "map-reconcile",
            "kind": "map-reconcile",
            "message": (
                "デプロイを記録しました。全貌マップ (application-map) を "
                "`/beacon-map` で reconcile (= 足す＆消す) して、"
                "今回の surface 変化を地図に反映してください。"
            ),
            "created_at": now_iso,
            "refreshed_at": now_iso,
        }
        with open(os.path.join(triggers_dir, "map-reconcile.json"), "w", encoding="utf-8") as f:
            json.dump(trigger_data, f, ensure_ascii=False)
            f.write("\n")
    except OSError:
        return


def _fire_graph_reseed_trigger() -> None:
    try:
        import code_graph_store
        doc = get_store().get_document(code_graph_store.NODES_DOC_ID)
    except Exception:
        return
    if not doc:
        return
    try:
        triggers_dir = _get_triggers_dir()
        os.makedirs(triggers_dir, exist_ok=True)
        import datetime
        now_iso = datetime.datetime.now().isoformat()
        trigger_data = {
            "name": "graph-reseed",
            "kind": "graph-reseed",
            "message": (
                "デプロイを記録しました。コード理解グラフ (code-graph) が現在ソースと"
                "ズレていないか `python3 scripts/check-graph-drift.py` で照合し、"
                "drift があれば `python3 scripts/seed-code-graph.py --derive --update` で"
                "再 seed してください (照合が先、再 seed は drift 時のみ = cloud 書き込みを"
                "無条件に走らせない。出荷で module / 依存 / surface が動いた可能性があります)。"
            ),
            "created_at": now_iso,
            "refreshed_at": now_iso,
        }
        with open(os.path.join(triggers_dir, "graph-reseed.json"), "w", encoding="utf-8") as f:
            json.dump(trigger_data, f, ensure_ascii=False)
            f.write("\n")
    except OSError:
        return


def _next_deploy_id(data: dict, date_str: str) -> str:
    prefix = f"deploy-{date_str.replace('-', '')[:8]}"
    nums = []
    for d in data.get("deployments", []):
        if d["id"].startswith(prefix + "-"):
            try:
                nums.append(int(d["id"][len(prefix) + 1:]))
            except ValueError:
                pass
    n = (max(nums) + 1) if nums else 1
    return f"{prefix}-{n}"


def _next_release_id(data: dict, date_str: str) -> str:
    prefix = f"release-{date_str.replace('-', '')[:8]}"
    nums = []
    for r in data.get("releases", []):
        if r["id"].startswith(prefix + "-"):
            try:
                nums.append(int(r["id"][len(prefix) + 1:]))
            except ValueError:
                pass
    n = (max(nums) + 1) if nums else 1
    return f"{prefix}-{n}"


def _is_default_prod_backend(environment, backend):
    return environment == "prod" and (backend or "") in ("", "default")


def _update_deployed_prod_marker(rev, json_mode=False):
    result = {"rev": (rev or "").strip(), "updated": False, "error": None}
    rev = result["rev"]
    if not rev:
        result["error"] = "no rev to mark"
        return result
    try:
        git_write_port.tag_force("deployed-prod", rev, timeout=10)
    except Exception as e:
        result["error"] = f"tag failed: {e}"
        if not json_mode:
            print(f"  ⚠ deployed-prod タグの更新に失敗しました ({e}). "
                  f"監視は次回の記録で追随します。")
        return result
    try:
        git_write_port.push_tag_force("origin", "deployed-prod", timeout=30)
        result["updated"] = True
        if not json_mode:
            print(f"  deployed-prod → {rev} (deploy-health 監視の基準を更新)")
    except Exception as e:
        result["error"] = f"push failed: {e}"
        if not json_mode:
            print(f"  ⚠ deployed-prod タグの push に失敗しました ({e}). "
                  f"`git push -f origin deployed-prod` を手動で実行してください。")
    return result


_DEPLOY_COMPLETION_TERMINAL_STATES = {occupation.CLASS_MILESTONE: ("done", "observing")}


def cmd_deploy_record():
    mode = os.environ.get("BEACON_MODE", "")
    revision = os.environ.get("BEACON_REVISION", "")
    semver = os.environ.get("BEACON_SEMVER", "")
    version = os.environ.get("BEACON_VERSION", "") or semver
    description = os.environ.get("BEACON_DESCRIPTION", "")
    deploy_hash = os.environ.get("BEACON_HASH", "")
    deploy_date = os.environ.get("BEACON_DATE", "")
    insert_before = os.environ.get("BEACON_INSERT_BEFORE", "")
    type_override = os.environ.get("BEACON_TYPE", "")
    environment = os.environ.get("BEACON_ENVIRONMENT", "prod")
    backend = os.environ.get("BEACON_BACKEND", "").strip()
    if not backend:
        try:
            import profile as _profile
            backend = _profile.resolve_active_profile().name or ""
        except Exception:
            backend = ""
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    data = load_project()
    now = deploy_date or core._now_iso()
    today = now[:10]

    if deploy_hash:
        try:
            deploy_hash = git_read_port.rev_parse_short(deploy_hash)
        except Exception:
            pass

    deployments = data.get("deployments", [])
    if insert_before:
        idx = next((i for i, d in enumerate(deployments) if d["id"] == insert_before), len(deployments))
        prev_hash = deployments[idx - 1]["git_hash"] if idx > 0 else ""
        after_hash = deploy_hash or (deployments[idx]["git_hash"] if idx < len(deployments) else "HEAD")
    else:
        prev_hash = deployments[-1]["git_hash"] if deployments else ""
        after_hash = deploy_hash or "HEAD"

    try:
        new_commits = git_read_port.log_commits(prev_hash, after_hash, 50)
    except Exception:
        new_commits = []

    head_hash = deploy_hash or (new_commits[0]["hash"] if new_commits
                                else git_read_port.rev_parse_short("HEAD"))

    commit_hashes = [c["hash"] for c in new_commits]
    deliverable_kinds = occupation.deliverable_bearing_classes(data)

    previously_deployed: set[str] = set()
    for d in deployments:
        previously_deployed.update(d.get("newly_completed_ms", []))
        previously_deployed.update(d.get("milestones", []))
        previously_deployed.update(d.get("target_ids", []))

    attributed_target_ids: set[str] = set()
    assigned_hashes: set[str] = set()
    newly_completed: set[str] = set()
    patch_ms: set[str] = set()
    milestone_commits: dict[str, list[str]] = {}

    for kind in deliverable_kinds:
        terminal_states = _DEPLOY_COMPLETION_TERMINAL_STATES.get(kind, ())
        for target in occupation.target_records(data, kind):
            tid = target.get("id")
            if not tid:
                continue
            status = target.get("status", "")
            matched: list[str] = []

            def _scan(entries, _matched=matched, _commit_hashes=commit_hashes):
                for e in entries:
                    if e.get("type") == "commit":
                        h = (e.get("meta") or {}).get("hash", "")
                        if h:
                            for c in _commit_hashes:
                                if (h.startswith(c) or c.startswith(h)) and c not in _matched:
                                    _matched.append(c)
                    for child in e.get("entries", []):
                        _scan([child], _matched, _commit_hashes)
            _scan(target.get("entries", []))

            if not matched:
                continue
            attributed_target_ids.add(tid)
            assigned_hashes.update(matched)
            if terminal_states:
                milestone_commits[tid] = matched
                if status in terminal_states and tid not in previously_deployed:
                    newly_completed.add(tid)
                else:
                    patch_ms.add(tid)

    unassigned_commits = [c for c in commit_hashes if c not in assigned_hashes]

    deploy_type = type_override if type_override in ("major", "minor") else ("major" if newly_completed else "minor")
    affected_ms = sorted(newly_completed if newly_completed else patch_ms)
    target_ids = sorted(attributed_target_ids)

    _target_by_id = {r.get("id"): r for k in deliverable_kinds
                     for r in occupation.target_records(data, k) if r.get("id")}

    if mode == "prepare":
        def _target_context(tid):
            rec = _target_by_id.get(tid, {})
            entries = []
            def _collect(es):
                for e in es:
                    if e.get("type") == "commit" and len(entries) < 5:
                        h = (e.get("meta") or {}).get("hash", "")
                        if h and any(h.startswith(c) or c.startswith(h) for c in commit_hashes):
                            entries.append({"id": e.get("id",""), "description": e.get("description",""), "hash": h})
                    for child in e.get("entries", []):
                        _collect([child])
            _collect(rec.get("entries", []))
            return {"id": tid, "title": rec.get("title", tid), "commit_entries": entries}

        payload = {
            "deploy_type": "major" if newly_completed else "minor",
            "new_commits": new_commits[:20],
            "target_ids": [_target_context(tid) for tid in target_ids],
            "newly_completed_ms": [_target_context(mid) for mid in sorted(newly_completed)],
            "patch_ms": [_target_context(mid) for mid in sorted(patch_ms)],
            "unassigned_commits": unassigned_commits,
            "last_deploy": {"id": deployments[-1]["id"], "date": deployments[-1].get("date","")} if deployments else None,
        }
        print(json.dumps(payload, ensure_ascii=False))
        return

    if not description:
        ms_titles = [_target_by_id[mid].get("title", mid)
                     for mid in affected_ms if mid in _target_by_id]
        description = "・".join(ms_titles) if ms_titles else "deploy"

    deploy_id = _next_deploy_id(data, today)

    links_to = []
    if deploy_type == "minor":
        for d in reversed(deployments):
            if d.get("type") == "major":
                prior_targets = set(d.get("milestones", [])) | set(d.get("target_ids", []))
                if prior_targets.intersection(target_ids):
                    links_to.append(d["id"])
            if len(links_to) >= 3:
                break

    deploy_entry = {
        "id": deploy_id,
        "type": deploy_type,
        "date": now,
        "git_hash": head_hash,
        "environment": environment,
        "milestones": affected_ms,
        "newly_completed_ms": sorted(newly_completed),
        "patch_ms": sorted(patch_ms),
        "milestone_commits": milestone_commits,
        "unassigned_commits": unassigned_commits,
        "commit_hashes": commit_hashes,
        "description": description,
        "linked_release": None,
    }
    if revision:
        deploy_entry["cloud_run_revision"] = revision
    if version:
        deploy_entry["version"] = version
    if backend:
        deploy_entry["backend"] = backend
    if links_to:
        deploy_entry["links_to"] = links_to
    if target_ids:
        deploy_entry["target_ids"] = target_ids

    release_entry = None
    if semver:
        release_id = _next_release_id(data, today)
        release_entry = {
            "id": release_id,
            "date": now,
            "semver": semver,
            "deploy_ids": [deploy_id],
            "description": description,
        }
        if version and version != semver:
            release_entry["version"] = version
        deploy_entry["linked_release"] = release_id
        data.setdefault("releases", []).append(release_entry)
        try:
            git_write_port.tag(semver)
            if not json_mode:
                print(f"Tagged: {semver}")
        except subprocess.CalledProcessError:
            if not json_mode:
                print(f"Warning: git tag {semver} already exists or failed")

    dep_list = data.setdefault("deployments", [])
    if insert_before:
        idx = next((i for i, d in enumerate(dep_list) if d["id"] == insert_before), len(dep_list))
        dep_list.insert(idx, deploy_entry)
    else:
        dep_list.append(deploy_entry)
    save_project(data)

    marker_result = None
    if _is_default_prod_backend(environment, backend):
        marker_result = _update_deployed_prod_marker(head_hash, json_mode)

    _fire_map_reconcile_trigger()
    _fire_graph_reseed_trigger()

    if json_mode:
        out = {"deploy": deploy_entry}
        if release_entry:
            out["release"] = release_entry
        if marker_result is not None:
            out["deployed_prod_marker"] = marker_result
        print(json.dumps(out, ensure_ascii=False))
    else:
        icon = "◉" if deploy_type == "major" else "○"
        ms_str = " ".join(f"[{m}]" for m in affected_ms) or "(no MS detected)"
        ver_str = f" {version}" if version and not semver else ""
        backend_str = f" <backend={backend}>" if backend else ""
        print(f"{icon} {deploy_id}{ver_str} [{deploy_type}]{backend_str} {ms_str}")
        print(f"  {description}")
        if semver:
            print(f"  Release: {release_entry['id']} ({semver})")
        if links_to:
            print(f"  Patches: {', '.join(links_to)}")


def cmd_deploy_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    env_filter = os.environ.get("BEACON_ENVIRONMENT", "")
    backend_filter = os.environ.get("BEACON_BACKEND", "").strip()
    data = load_project()
    deployments = data.get("deployments", [])
    releases = {r["id"]: r for r in data.get("releases", [])}

    if env_filter:
        deployments = [d for d in deployments if d.get("environment", "prod") == env_filter]
    if backend_filter:
        deployments = [d for d in deployments if d.get("backend", "") == backend_filter]

    if json_mode:
        print(json.dumps({"deployments": deployments, "releases": list(releases.values())},
                         ensure_ascii=False))
        return

    if not deployments:
        msg = f"No deployments recorded for env='{env_filter}'." if env_filter else "No deployments recorded yet."
        print(msg)
        return

    for d in reversed(deployments):
        icon = "◉" if d.get("type") == "major" else "○"
        rel = releases.get(d.get("linked_release", ""))
        semver_str = f" {rel['semver']}" if rel and rel.get("semver") else ""
        ms_str = " ".join(d.get("milestones", [])) or "-"
        env_str = f" [{d.get('environment', 'prod')}]" if d.get("environment") not in (None, "prod") else ""
        backend_str = f" <{d['backend']}>" if d.get("backend") else ""
        print(f"{icon} {d['id']}{semver_str}  {d['date'][:10]}  [{d.get('type','')}]{env_str}{backend_str}  {ms_str}")
        print(f"   {d.get('description', '')}")
        if d.get("links_to"):
            print(f"   patches: {', '.join(d['links_to'])}")


def cmd_deploy_delete():
    print("Error: 'beacon deploy delete' is deprecated.")
    print("  Deploy records are immutable facts — they cannot be physically deleted.")
    print("  To mark a record as invalid: beacon deploy void <id> --reason \"...\"")
    sys.exit(1)


def cmd_deploy_rollback():
    reason = os.environ.get("BEACON_REASON", "")
    execute = os.environ.get("BEACON_EXECUTE", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    service_override = os.environ.get("BEACON_SERVICE", "")

    if not reason:
        print("Error: --reason is required for deploy rollback.", file=sys.stderr)
        print("  Example: beacon deploy rollback --reason \"high error rate on prod\"",
              file=sys.stderr)
        sys.exit(1)

    data = load_project()
    deployments = data.get("deployments", []) or []
    active = [d for d in deployments if not d.get("voided")]
    if not active:
        print("Error: no active deployments to roll back.", file=sys.stderr)
        sys.exit(1)
    active.sort(key=lambda d: d.get("deployed_at") or d.get("date", ""), reverse=True)

    current = active[0]
    service = service_override or current.get("service", "")
    previous = None
    for d in active[1:]:
        if not service or d.get("service") == service:
            previous = d
            break

    if not previous:
        print(
            "Error: cannot determine rollback target — only one active deploy "
            "exists for this service. Roll forward instead.",
            file=sys.stderr,
        )
        sys.exit(1)

    prev_rev = previous.get("revision", "") or previous.get("meta", {}).get("revision", "")
    if not prev_rev:
        print(
            "Error: previous deploy has no `revision` recorded — cannot construct "
            "the gcloud update-traffic command. Add it with "
            f"`beacon deploy update {previous['id']} --revision <rev>`.",
            file=sys.stderr,
        )
        sys.exit(1)

    region = current.get("region", "") or os.environ.get("BEACON_REGION", "asia-northeast1")
    gcloud_cmd = cloud_run_port.update_traffic_argv(service, prev_rev, region)
    cmd_str = " ".join(gcloud_cmd)

    print(f"Rolling back {service}:")
    print(f"  current  → {current['id']}  rev={current.get('revision', '?')}")
    print(f"  rollback → {previous['id']}  rev={prev_rev}")
    print(f"  command  → {cmd_str}")
    print()

    if execute:
        print("=> executing gcloud command...")
        r = cloud_run_port.execute(gcloud_cmd)
        if r.returncode != 0:
            print("Error: gcloud command failed; deploy record NOT voided.", file=sys.stderr)
            sys.exit(r.returncode)
    else:
        print(
            "Not executed. Run the command above, then re-invoke with --execute "
            "to mark the deploy as voided automatically."
        )
        if not json_mode:
            sys.exit(0)

    try:
        import operations
        project_id = _project_id_for_ops()

        full_reason = f"rolled back to {previous['id']} ({prev_rev}): {reason}"

        def op(d):
            voided = core.deploy_void(d, current["id"], reason=full_reason)
            return d, voided

        voided = operations.apply_operation(
            project_id, op, op_name="deploy.rollback", reason=full_reason,
        )
    except Exception as e:
        print(f"Warning: failed to void deploy record: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps({
            "voided_deploy": current["id"],
            "rollback_target": previous["id"],
            "rollback_revision": prev_rev,
            "executed": execute,
        }, ensure_ascii=False))
    else:
        print(f"✓ Voided {current['id']} with reason: {full_reason}")


def cmd_deploy_void():
    deploy_id = os.environ.get("BEACON_DEPLOY_ID", "")
    reason = os.environ.get("BEACON_REASON", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not deploy_id:
        print("Error: deploy ID required", file=sys.stderr)
        sys.exit(1)
    if not reason:
        print("Error: --reason is required for deploy void.", file=sys.stderr)
        print("  Example: beacon deploy void <id> --reason \"誤ったハッシュで記録\"", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    try:
        dep = core.deploy_void(data, deploy_id, reason=reason)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    save_project(data, op={"op": "deploy_void", "deploy_id": dep["id"], "reason": reason})
    if json_mode:
        print(json.dumps({"id": dep["id"], "voided": True}, ensure_ascii=False))
    else:
        print(f"Voided: {dep['id']}")
        print(f"  Reason: {reason}")
