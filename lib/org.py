from __future__ import annotations

ORG_ROLE_OWNER = "owner"
ORG_ROLE_ADMIN = "admin"
ORG_ROLE_MEMBER = "member"
VALID_ORG_ROLES = {ORG_ROLE_OWNER, ORG_ROLE_ADMIN, ORG_ROLE_MEMBER}

ORG_DESTRUCTIVE_ROLES = {ORG_ROLE_OWNER}

INVITABLE_ORG_ROLES = {ORG_ROLE_MEMBER, ORG_ROLE_ADMIN}


def is_destructive_allowed(org: dict, user_id: str) -> bool:
    return org_member_role(org, user_id) in ORG_DESTRUCTIVE_ROLES


def assert_org_deletable(org: dict) -> None:
    if not org:
        raise ValueError("org not found")
    if org.get("personal") or is_personal_org_id(org.get("org_id", "")):
        raise ValueError(
            "personal org (個人組織) は削除できません "
            "(自動生成の器のため。team org のみ削除可)")


def validate_invitable_role(role: str) -> str:
    if role not in INVITABLE_ORG_ROLES:
        raise ValueError(f"invalid role '{role}' (member or admin)")
    return role

_PERSONAL_ORG_PREFIX = "org-p-"


_TEAM_ORG_PREFIX = "org-t-"


def mint_org_id() -> str:
    import secrets
    return f"{_TEAM_ORG_PREFIX}{secrets.token_hex(4)}"


def is_team_org_id(org_id: str) -> bool:
    return isinstance(org_id, str) and org_id.startswith(_TEAM_ORG_PREFIX)


def new_org(name: str, *, creator_user_id: str, creator_email: str = "",
            now: str, org_id: str = "") -> dict:
    if not name or not name.strip():
        raise ValueError("org name is required")
    if not creator_user_id:
        raise ValueError("creator_user_id is required to create an org")
    return {
        "org_id": org_id or mint_org_id(),
        "name": name.strip(),
        "personal": False,
        "members": [
            {
                "user_id": creator_user_id,
                "email": creator_email,
                "role": ORG_ROLE_OWNER,
                "added_at": now,
                "added_by": creator_user_id,
            }
        ],
        "created_at": now,
    }


def personal_org_id(user_id: str) -> str:
    if not user_id:
        raise ValueError("user_id is required to derive a personal org id")
    return f"{_PERSONAL_ORG_PREFIX}{user_id}"


def is_personal_org_id(org_id: str) -> bool:
    return isinstance(org_id, str) and org_id.startswith(_PERSONAL_ORG_PREFIX)


def build_personal_org(user_id: str, email: str = "", *, now: str) -> dict:
    if not user_id:
        raise ValueError("user_id is required to build a personal org")
    return {
        "org_id": personal_org_id(user_id),
        "name": email or user_id,
        "personal": True,
        "personal_for": user_id,
        "members": [
            {
                "user_id": user_id,
                "email": email,
                "role": ORG_ROLE_OWNER,
                "added_at": now,
                "added_by": user_id,
            }
        ],
        "created_at": now,
    }


def org_member_role(org: dict, user_id: str) -> str:
    if not org or not user_id:
        return ""
    for m in org.get("members", []) or []:
        if m.get("user_id") == user_id:
            return m.get("role", ORG_ROLE_MEMBER)
    return ""


def is_org_member(org: dict, user_id: str) -> bool:
    return bool(org_member_role(org, user_id))


def find_org_member(org: dict, ident: str) -> dict:
    if not org or not ident:
        return {}
    for m in org.get("members", []) or []:
        if m.get("user_id") == ident or (m.get("email") and m.get("email") == ident):
            return m
    return {}


def add_org_member(org: dict, user_id: str, *, role: str = ORG_ROLE_MEMBER,
                   email: str = "", added_by: str = "", now: str) -> dict:
    if role not in VALID_ORG_ROLES:
        raise ValueError(
            f"invalid org role: {role!r} (valid: {sorted(VALID_ORG_ROLES)})"
        )
    if not user_id:
        raise ValueError("user_id is required to add an org member")
    members = org.setdefault("members", [])
    for m in members:
        if m.get("user_id") == user_id:
            m["role"] = role
            if email:
                m["email"] = email
            return org
    members.append({
        "user_id": user_id,
        "email": email,
        "role": role,
        "added_at": now,
        "added_by": added_by or user_id,
    })
    return org


def remove_org_member(org: dict, user_id: str) -> bool:
    members = org.get("members", []) or []
    target = next((m for m in members if m.get("user_id") == user_id), None)
    if target is None:
        return False
    if target.get("role") == ORG_ROLE_OWNER:
        owners = [m for m in members if m.get("role") == ORG_ROLE_OWNER]
        if len(owners) <= 1:
            raise ValueError("cannot remove the last owner of an org")
    org["members"] = [m for m in members if m.get("user_id") != user_id]
    return True


def is_external_guest(org: dict, user_id: str, *, participates_in_project: bool) -> bool:
    return bool(participates_in_project) and not is_org_member(org, user_id)


def external_guest_user_ids(org: dict, member_user_ids) -> set:
    if not org or not is_team_org_id(org.get("org_id", "")):
        return set()
    org_ids = {m.get("user_id") for m in (org.get("members") or []) if m.get("user_id")}
    return {uid for uid in (member_user_ids or []) if uid and uid not in org_ids}


def project_org_id(project: dict) -> str:
    explicit = project.get("org_id")
    if explicit:
        return explicit
    owner = project.get("owner")
    if owner:
        return personal_org_id(owner)
    return ""


def rehome_project(project: dict, target_org_id: str) -> str:
    if not target_org_id or not target_org_id.strip():
        raise ValueError("target org_id is required to re-home a project")
    target_org_id = target_org_id.strip()
    if not (is_personal_org_id(target_org_id) or is_team_org_id(target_org_id)):
        raise ValueError(
            f"invalid org id '{target_org_id}' "
            "(personal 'org-p-…' か team 'org-t-…' の id を指定してください)")
    previous = project_org_id(project)
    project["org_id"] = target_org_id
    return previous


def stamp_project_org(project: dict) -> bool:
    if project.get("org_id"):
        return False
    owner = project.get("owner")
    if not owner:
        return False
    project["org_id"] = personal_org_id(owner)
    return True
