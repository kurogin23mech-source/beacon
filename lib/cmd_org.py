#!/usr/bin/env python3
import json
import os
import sys
from typing import Optional

from store import get_store
import core

from commands_shared import (
    get_project_file,
    load_project,
    _is_cloud_mode,
    _resolve_active_api_url,
    _extract_token,
    _project_id_for_ops,
    _resolve_creator_identity,
    _rename_local_project_json_for_cloud_cutover,
)


def cmd_org_create():
    name = os.environ.get("BEACON_ORG_NAME", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not name:
        print("Error: org name is required (beacon org create \"名前\")",
              file=sys.stderr)
        sys.exit(1)

    user_id, email, _ = _resolve_creator_identity()
    try:
        doc = get_store().create_org(
            name=name, creator_user_id=user_id, creator_email=email)
    except (ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(doc, ensure_ascii=False))
    else:
        print(f"Created org {doc['org_id']} \"{doc['name']}\"")
        owner = (doc.get("members") or [{}])[0]
        print(f"  owner: {owner.get('email') or owner.get('user_id')}")
        print("  組織に社員を招く導線 (org invite) は後続 e-4232 で追加予定です。"
              "招いても所属だけで、必要な project に `beacon member add` で参加させて"
              "初めてその project が見えます (participation-only)。")


def cmd_org_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    all_orgs = os.environ.get("BEACON_ORG_ALL", "") == "1"

    if all_orgs:
        if _is_cloud_mode():
            print("Error: --all は local mode 専用です "
                  "(cloud では自分が member の org のみ表示されます)。",
                  file=sys.stderr)
            sys.exit(1)
        user_id = None
    else:
        uid, _, _ = _resolve_creator_identity()
        if not uid:
            print("Error: 自分の identity が解決できませんでした (member 一覧を絞れません)。\n"
                  "  `beacon member whoami` で確認するか、全件を見るなら --all を指定してください。",
                  file=sys.stderr)
            sys.exit(1)
        user_id = uid

    try:
        orgs = get_store().list_orgs(user_id=user_id)
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(orgs, ensure_ascii=False, indent=2))
        return

    if not orgs:
        print("(no orgs yet — `beacon org create \"名前\"` で最初の組織を立てる)")
        return

    print(f"Orgs ({len(orgs)}):")
    for o in orgs:
        members = o.get("members") or []
        personal = " [personal]" if o.get("personal") else ""
        print(f"  {o.get('org_id')} \"{o.get('name')}\"{personal} "
              f"— members: {len(members)}")


def cmd_org_show():
    org_id = os.environ.get("BEACON_ORG_ID", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not org_id:
        print("Error: org id is required (beacon org show <org-id>)",
              file=sys.stderr)
        sys.exit(1)

    try:
        doc = get_store().get_org(org_id)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        print("  自分が member の org は `beacon org list` で確認できます "
              "(member でない org も not found として扱われます)。", file=sys.stderr)
        sys.exit(1)
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
        return

    personal = " [personal]" if doc.get("personal") else ""
    print(f"Org {doc.get('org_id')} \"{doc.get('name')}\"{personal}")
    print(f"  created: {doc.get('created_at', '')}")
    members = doc.get("members") or []
    print(f"  members ({len(members)}):")
    for m in members:
        print(f"    - {m.get('email') or m.get('user_id')} ({m.get('role')})")


def cmd_org_add_member():
    org_id = os.environ.get("BEACON_ORG_ID", "").strip()
    email = os.environ.get("BEACON_ORG_EMAIL", "").strip()
    role = os.environ.get("BEACON_ORG_ROLE", "").strip() or "member"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not org_id or not email:
        print("Usage: beacon org add-member <org-id> <email> [--role member|admin]",
              file=sys.stderr)
        sys.exit(1)
    try:
        org = get_store().add_org_member(org_id, email=email, role=role)
    except (ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(org, ensure_ascii=False))
    else:
        print(f"Added {email} to org {org.get('org_id')} "
              f"\"{org.get('name')}\" (role={role})")
        print("  所属のみ付与しました (即時、承諾フローなし)。"
              "この社員はまだどの project も見えません。")
        print("  アクセスは必要な project で `beacon member add` を実行して初めて付きます "
              "(participation-only)。")


def cmd_org_remove_member():
    org_id = os.environ.get("BEACON_ORG_ID", "").strip()
    target = os.environ.get("BEACON_ORG_MEMBER", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not org_id or not target:
        print("Usage: beacon org remove-member <org-id> <email-or-userid>",
              file=sys.stderr)
        sys.exit(1)
    try:
        org = get_store().remove_org_member(org_id, target=target)
    except (ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(org, ensure_ascii=False))
    else:
        print(f"Removed {target} from org {org.get('org_id')} "
              f"\"{org.get('name')}\"")
        print(f"  remaining members: {len(org.get('members') or [])}")


def cmd_org_delete():
    org_id = os.environ.get("BEACON_ORG_ID", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not org_id:
        print("Error: org id is required (beacon org delete <org-id>)",
              file=sys.stderr)
        sys.exit(1)
    try:
        result = get_store().delete_org(org_id)
    except (ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"Deleted org {result.get('org_id')}")
        print("  この org に home していた project があれば、所属 org が無くなります。"
              "先に `beacon org rehome <project> --to <別org>` で移しておくのが安全です。")


def cmd_org_rehome():
    project_id = os.environ.get("BEACON_ORG_REHOME_PROJECT", "").strip()
    target_org_id = os.environ.get("BEACON_ORG_REHOME_TARGET", "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not project_id or not target_org_id:
        print("Usage: beacon org rehome <project-id> --to <org-id> [--json]",
              file=sys.stderr)
        sys.exit(1)
    try:
        result = get_store().rehome_project(
            project_id, target_org_id=target_org_id)
    except (ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
    else:
        prev = result.get("previous_org_id") or "(none)"
        print(f"Re-homed project {result.get('project_id')} "
              f"→ org {result.get('org_id')} (was: {prev})")
        print("  project の identity と履歴は保たれています (org_id リンクのみ変更)。")
        print("  開示は移動後の org 基準で即座に再評価されます "
              "(参加していない社員には引き続き見えません = participation-only)。")


def cmd_member_add():
    import operations

    member_id = (os.environ.get("BEACON_MEMBER_ID", "") or "").strip()
    name = os.environ.get("BEACON_MEMBER_NAME", "")
    email = os.environ.get("BEACON_MEMBER_EMAIL", "")
    role = os.environ.get("BEACON_MEMBER_ROLE", "") or "contributor"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not member_id:
        print("Error: member id is required", file=sys.stderr)
        print("Usage: beacon member add <id> [--name N] [--email E] [--role owner|maintainer|contributor|viewer]",
              file=sys.stderr)
        sys.exit(1)

    project_id = _project_id_for_ops()

    def op(data):
        new_member = core.member_add(data, member_id, name=name, email=email, role=role)
        return data, new_member

    try:
        new_member = operations.apply_operation(
            project_id, op,
            op_name="member.add",
            reason=f"add member {member_id} as {role}",
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(new_member, ensure_ascii=False))
    else:
        print(f"Added member {new_member['id']} ({new_member['role']})")
        print("  note: this adds a Beacon project member. GitHub repo")
        print("  collaborator access is separate — set via `gh repo edit --add-collaborator <user>`.")


def _build_owner_row(data: dict) -> Optional[dict]:
    owner_id = (data.get("owner") or "").strip()
    if not owner_id:
        return None

    email = ""
    display_name = ""

    for m in core.members_list(data):
        if not isinstance(m, dict):
            continue
        if (m.get("user_id") or "") == owner_id:
            email = m.get("email", "") or email
            display_name = m.get("display_name", "") or m.get("name", "") or display_name
            break

    if not email or not display_name:
        try:
            project_file = get_project_file()
            beacon_dir = os.path.dirname(project_file) or ".beacon"
            cloud_json = os.path.join(beacon_dir, "cloud.json")
            if os.path.exists(cloud_json):
                with open(cloud_json, "r", encoding="utf-8") as f:
                    pid = (json.load(f) or {}).get("project_id", "")
                if pid:
                    from auth import load_credentials
                    creds = load_credentials()
                    if creds is not None:
                        api_url = _resolve_active_api_url()
                        from api_client import ApiClient
                        client = ApiClient(api_url, _extract_token(creds))
                        resp = client.get(f"/api/projects/{pid}/members")
                        if isinstance(resp, dict):
                            email = email or (resp.get("owner_email") or "")
                            display_name = display_name or (
                                resp.get("owner_display_name") or ""
                            )
        except Exception:
            pass

    return {
        "user_id": owner_id,
        "email": email,
        "display_name": display_name,
        "role": "owner",
        "source": "project.owner",
    }


def _member_identity(m: dict) -> str:
    return (m.get("user_id") or m.get("id") or "") if isinstance(m, dict) else ""


def _annotate_external_guests(project: dict, members: list) -> None:
    import org as org_mod
    for m in members:
        if isinstance(m, dict):
            m["external_guest"] = False
    org_id = org_mod.project_org_id(project)
    if not org_id or not org_mod.is_team_org_id(org_id):
        return
    try:
        org = get_store().get_org(org_id)
    except (ValueError, RuntimeError):
        return
    guest_ids = org_mod.external_guest_user_ids(
        org, [_member_identity(m) for m in members if isinstance(m, dict)])
    for m in members:
        if isinstance(m, dict) and _member_identity(m) in guest_ids:
            m["external_guest"] = True


def cmd_member_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()
    members = list(core.members_list(data))

    owner_row = _build_owner_row(data)
    if owner_row is not None:
        owner_id = owner_row["user_id"]
        already_in_members = any(
            isinstance(m, dict)
            and (m.get("user_id") or "") == owner_id
            and (m.get("role") or "") == "owner"
            for m in members
        )
        if not already_in_members:
            members = [owner_row, *members]

    _annotate_external_guests(data, members)

    if json_mode:
        print(json.dumps(members, ensure_ascii=False, indent=2))
        return
    if not members:
        print("(no members — `beacon member add <id>` to add the first one)")
        return
    print(f"Members ({len(members)}):")
    def label(m):
        return (m.get("display_name") or m.get("name") or
                m.get("id") or m.get("user_id") or m.get("email") or "?")
    width = max(len(str(label(m))) for m in members) + 2
    for m in members:
        role = m.get("role", "?")
        lbl = label(m)
        email = m.get("email", "")
        extras = []
        if email and email != lbl:
            extras.append(email)
        if m.get("external_guest"):
            extras.append("external guest")
        extras_str = f"  ({', '.join(extras)})" if extras else ""
        print(f"  {str(lbl):<{width}} {role:<11}{extras_str}")


def cmd_member_remove():
    import operations

    member_id = (os.environ.get("BEACON_MEMBER_ID", "") or "").strip()
    reason = os.environ.get("BEACON_REASON", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not member_id:
        print("Error: member id is required", file=sys.stderr)
        sys.exit(1)
    if not reason:
        print(
            "Error: --reason is required for member remove "
            "(audit trail per CORE doc data-immutability-principle)",
            file=sys.stderr,
        )
        sys.exit(1)

    project_id = _project_id_for_ops()

    def op(data):
        removed = core.member_remove(data, member_id, reason=reason)
        return data, removed

    try:
        removed = operations.apply_operation(
            project_id, op,
            op_name="member.remove",
            reason=reason,
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(removed, ensure_ascii=False))
    else:
        print(f"Removed member {removed['id']}")


def cmd_member_role():
    import operations

    member_id = (os.environ.get("BEACON_MEMBER_ID", "") or "").strip()
    role = (os.environ.get("BEACON_MEMBER_ROLE", "") or "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not member_id or not role:
        print("Error: member id and role are required", file=sys.stderr)
        print("Usage: beacon member role <id> <owner|maintainer|contributor|viewer>",
              file=sys.stderr)
        sys.exit(1)

    project_id = _project_id_for_ops()

    def op(data):
        updated = core.member_set_role(data, member_id, role)
        return data, updated

    try:
        updated = operations.apply_operation(
            project_id, op,
            op_name="member.role",
            reason=f"set role of {member_id} to {role}",
        )
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if json_mode:
        print(json.dumps(updated, ensure_ascii=False))
    else:
        print(f"Set {updated['id']} role to {updated['role']}")


def _resolve_cloud_project_id() -> tuple[str, "object", "object"]:
    from auth import load_credentials
    creds = load_credentials()
    if creds is None:
        print("Not logged in. Run: beacon auth login", file=sys.stderr)
        sys.exit(1)
    api_url = _resolve_active_api_url()
    from api_client import ApiClient
    client = ApiClient(api_url, _extract_token(creds))
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    cloud_path = os.path.join(beacon_dir, "cloud.json")
    if not os.path.exists(cloud_path):
        print(
            "No cloud project bound to this cwd.\n"
            "Run `beacon cloud join <project-id>` or `beacon cloud setup` first.",
            file=sys.stderr,
        )
        sys.exit(1)
    try:
        with open(cloud_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        pid = cfg.get("project_id", "")
    except Exception as e:
        print(f"Error reading {cloud_path}: {e}", file=sys.stderr)
        sys.exit(1)
    if not pid:
        print(f"cloud.json has no project_id", file=sys.stderr)
        sys.exit(1)
    return pid, client, creds


def cmd_member_invite():
    email = (os.environ.get("BEACON_MEMBER_EMAIL", "") or "").strip()
    role = (os.environ.get("BEACON_MEMBER_ROLE", "") or "viewer").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not email:
        print("Error: email is required", file=sys.stderr)
        print("Usage: beacon member invite <email> [--role viewer|editor]",
              file=sys.stderr)
        sys.exit(1)
    pid, client, _ = _resolve_cloud_project_id()
    try:
        resp = client.post(
            f"/api/projects/{pid}/invitations",
            {"email": email, "role": role},
        )
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    if json_mode:
        print(json.dumps(resp, ensure_ascii=False))
        return
    url = resp.get("url", "")
    exp = (resp.get("expires_at") or "")[:10]
    print(f"Invite URL for {email} ({role}):")
    print(f"  {url}")
    print(f"  expires: {exp}")
    print()
    print("  Send this URL to the invitee. It can only be used once.")
    print("  note: this adds a Beacon project member only. GitHub repo")
    print("  collaborator access is separate — set via")
    print("  `gh repo edit --add-collaborator <user>`.")


def cmd_member_invitation_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    pid, client, _ = _resolve_cloud_project_id()
    try:
        resp = client.get(f"/api/projects/{pid}/invitations")
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    items = resp.get("invitations", [])
    if json_mode:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    if not items:
        print("(no pending invitations)")
        return
    print(f"Pending invitations ({len(items)}):")
    for inv in items:
        exp = (inv.get("expires_at") or "")[:10]
        print(f"  {inv.get('id', '?'):<12} {inv.get('email', ''):<32} "
              f"{inv.get('role', ''):<8} expires {exp}")


def cmd_member_invitation_cancel():
    invitation_id = (os.environ.get("BEACON_INVITATION_ID", "") or "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not invitation_id:
        print("Error: invitation id required", file=sys.stderr)
        print("Usage: beacon member invitation cancel <id>", file=sys.stderr)
        sys.exit(1)
    pid, client, _ = _resolve_cloud_project_id()
    try:
        resp = client.delete(f"/api/projects/{pid}/invitations/{invitation_id}")
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    if json_mode:
        print(json.dumps(resp, ensure_ascii=False))
        return
    inv = resp.get("invitation") or {}
    print(f"Cancelled invitation {invitation_id} ({inv.get('email', '')}).")


def cmd_member_join():
    token = (os.environ.get("BEACON_INVITE_TOKEN", "") or "").strip()
    display_name = (os.environ.get("BEACON_DISPLAY_NAME", "") or "").strip()
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    if not token:
        print("Error: --token is required", file=sys.stderr)
        print("Usage: beacon member join --token <token> [--display-name <name>]",
              file=sys.stderr)
        sys.exit(1)
    from auth import load_credentials
    creds = load_credentials()
    if creds is None:
        print("Not logged in. Run: beacon auth login first.", file=sys.stderr)
        sys.exit(1)
    api_url = _resolve_active_api_url()
    from api_client import ApiClient
    client = ApiClient(api_url, _extract_token(creds))
    try:
        resp = client.post(
            f"/api/invitations/{token}/accept",
            {"display_name": display_name},
        )
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    pid = resp.get("project_id", "")
    role = resp.get("role", "")
    if not pid:
        print(f"Server returned no project_id: {resp}", file=sys.stderr)
        sys.exit(1)
    try:
        data = client.get_project(pid)
    except RuntimeError as e:
        print(f"Joined project {pid}, but failed to fetch project doc: {e}",
              file=sys.stderr)
        sys.exit(1)
    core.validate_project(data)
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    os.makedirs(beacon_dir, exist_ok=True)
    cloud_config_path = os.path.join(beacon_dir, "cloud.json")
    with open(cloud_config_path, "w", encoding="utf-8") as f:
        json.dump({"project_id": pid, "api_url": api_url}, f,
                  indent=2, ensure_ascii=False)
        f.write("\n")
    _rename_local_project_json_for_cloud_cutover(get_project_file())
    if json_mode:
        print(json.dumps({
            "status": "joined",
            "project_id": pid,
            "project_name": data.get("name", ""),
            "role": role,
            "display_name": display_name,
        }, ensure_ascii=False))
        return
    print(f"Joined project {data.get('name', pid)} ({pid}) as {role}.")
    if display_name:
        print(f"  display name: {display_name}")
    print()
    print("Next steps:")
    print("  - Run `beacon channel install` in your work directory so other")
    print("    sessions can DM you.")
    print("  - In Claude Code, invoke `/beacon-onboard` to load project context.")
    print("  note: GitHub repo collaborator access is separate — ask the")
    print("  inviter if you need write access to the repo.")


def cmd_member_whoami():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    from auth import load_credentials
    creds = load_credentials()
    if creds is None:
        print("Not logged in. Run: beacon auth login", file=sys.stderr)
        sys.exit(1)
    api_url = _resolve_active_api_url()
    from api_client import ApiClient
    client = ApiClient(api_url, _extract_token(creds))
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    cloud_path = os.path.join(beacon_dir, "cloud.json")
    pid = ""
    if os.path.exists(cloud_path):
        try:
            with open(cloud_path, "r", encoding="utf-8") as f:
                pid = (json.load(f) or {}).get("project_id", "")
        except Exception:
            pid = ""
    email = ""
    sub = ""
    if isinstance(creds, dict):
        email = creds.get("email", "") or creds.get("user_email", "")
        sub = creds.get("sub", "") or creds.get("user_id", "")
    role = ""
    project_name = ""
    if pid:
        try:
            resp = client.get(f"/api/projects/{pid}/members")
            owner_email = resp.get("owner_email", "")
            if email and owner_email == email:
                role = "owner"
            else:
                for m in resp.get("members", []) or []:
                    if (m.get("email") or "") == email:
                        role = m.get("role", "")
                        break
            try:
                proj = client.get_project(pid)
                project_name = proj.get("name", "")
            except Exception:
                pass
        except RuntimeError:
            pass
    out = {
        "email": email,
        "user_id": sub,
        "project_id": pid,
        "project_name": project_name,
        "role": role,
    }
    if json_mode:
        print(json.dumps(out, ensure_ascii=False))
        return
    print(f"email:        {email or '(unknown — token has no email claim)'}")
    if sub:
        print(f"user_id:      {sub}")
    if pid:
        print(f"project_id:   {pid}")
        if project_name:
            print(f"project_name: {project_name}")
        print(f"role:         {role or '(not a member)'}")
    else:
        print("(no cloud project bound to this cwd — run `beacon cloud join <id>`)")
