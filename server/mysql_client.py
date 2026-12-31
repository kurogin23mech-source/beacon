from __future__ import annotations

import json
import os
import threading

try:
    import pymysql
    import pymysql.cursors
except ImportError:
    pymysql = None


_ENV = os.environ.get("BEACON_ENV", "dev").replace("-", "_")
TABLE_PREFIX = f"beacon_{_ENV}"

ENTITIES = [
    "projects",
    "users",
    "treks",
    "organizations",
    "master_accounts",
    "master_contacts",
    "cli_pairing",
    "retros",
    "documents",
    "document_revisions",
    "changelog",
    "notes",
    "bus_events",
    "bus_cursors",
    "bus_nonces",
    "bus_audit",
    "bus_event_approvals",
    "machine_keys",
    "operation_fires",
    "sessions",
    "session_logs",
    "operation_envelopes",
    "active_claims",
    "milestones",
    "entries",
    "opportunities",
    "accounts",
    "activities",
    "communications",
    "nurturings",
    "acquisitions",
    "trek_logs",
    "decision_events",
    "machines",
    "session_lookup",
]

TABLES = {entity: f"{TABLE_PREFIX}_{entity}" for entity in ENTITIES}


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
    "milestones": "milestone_id",
    "entries": "entry_composite_sk",
    "opportunities": "opportunity_id",
    "accounts": "account_id",
    "activities": "target_child_composite_sk",
    "communications": "target_child_composite_sk",
    "nurturings": "target_child_composite_sk",
    "decision_events": "decision_id",
}


def _table_name(entity: str) -> str:
    name = TABLES.get(entity)
    if name is not None:
        return name
    if entity in _ENSURED_DESCRIPTOR_ENTITIES:
        return f"{TABLE_PREFIX}_{entity}"
    raise KeyError(
        f"unknown entity {entity!r} (not a built-in, not an ensured descriptor "
        f"table); check for a typo or call ensure_target_tables first")


_LOCAL = threading.local()

_CONN_LOCK = threading.Lock()
_LIVE_CONNS: dict[int, object] = {}
_OPENED_TOTAL = 0


def _register_conn(conn: object) -> None:
    global _OPENED_TOTAL
    with _CONN_LOCK:
        _LIVE_CONNS[threading.get_ident()] = conn
        _OPENED_TOTAL += 1


def connection_stats() -> dict:
    with _CONN_LOCK:
        return {
            "backend": "mysql",
            "live_connections": len(_LIVE_CONNS),
            "opened_total": _OPENED_TOTAL,
        }


def _env(*names: str, default: str | None = None) -> str | None:
    for n in names:
        v = os.environ.get(n)
        if v is not None and v != "":
            return v
    return default


def _connect():
    if pymysql is None:
        raise RuntimeError("pymysql is not installed (= MySQL backend cannot be used)")
    return pymysql.connect(
        host=_env("BEACON_MYSQL_HOST", "MYSQL_HOST", default="127.0.0.1"),
        port=int(_env("BEACON_MYSQL_PORT", "MYSQL_PORT", default="3306")),
        user=_env("BEACON_MYSQL_USER", "MYSQL_USER"),
        password=_env("BEACON_MYSQL_PASSWORD", "MYSQL_PASSWORD") or "",
        database=_env("BEACON_MYSQL_DB", "MYSQL_DB", default="beacon"),
        charset="utf8mb4",
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
    )


def _conn():
    if pymysql is None:
        raise RuntimeError("pymysql is not installed (= MySQL backend cannot be used)")
    conn = getattr(_LOCAL, "conn", None)
    if conn is None:
        conn = _connect()
        _LOCAL.conn = conn
        _register_conn(conn)
        return conn
    try:
        conn.ping(reconnect=True)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        conn = _connect()
        _LOCAL.conn = conn
        _register_conn(conn)
    return conn


def _dumps(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def _get(entity: str, pk: str, sk: str = "") -> dict | None:
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT data FROM `{_table_name(entity)}` WHERE pk=%s AND sk=%s",
            (pk, sk),
        )
        row = cur.fetchone()
    if not row:
        return None
    return json.loads(row["data"])


def _put(entity: str, pk: str, data: dict, sk: str = "") -> None:
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO `{_table_name(entity)}` (pk, sk, data) "
            f"VALUES (%s, %s, %s) "
            f"ON DUPLICATE KEY UPDATE data=VALUES(data)",
            (pk, sk, _dumps(data)),
        )


def _insert_if_absent(entity: str, pk: str, data: dict, sk: str = "") -> bool:
    conn = _conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"INSERT INTO `{_table_name(entity)}` (pk, sk, data) "
                f"VALUES (%s, %s, %s)",
                (pk, sk, _dumps(data)),
            )
        return True
    except pymysql.err.IntegrityError:
        return False


def _delete(entity: str, pk: str, sk: str = "") -> bool:
    conn = _conn()
    with conn.cursor() as cur:
        n = cur.execute(
            f"DELETE FROM `{_table_name(entity)}` WHERE pk=%s AND sk=%s",
            (pk, sk),
        )
    return n > 0


def _delete_all(entity: str, pk: str) -> int:
    conn = _conn()
    with conn.cursor() as cur:
        return cur.execute(
            f"DELETE FROM `{_table_name(entity)}` WHERE pk=%s",
            (pk,),
        )


def _query_rows(entity: str, pk: str) -> list[tuple[str, dict]]:
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT sk, data FROM `{_table_name(entity)}` WHERE pk=%s",
            (pk,),
        )
        rows = cur.fetchall()
    return [(r["sk"], json.loads(r["data"])) for r in rows]


def _query_rows_with_path(entity: str, pk: str,
                          paths: tuple) -> list[tuple[str, dict]]:
    placeholders = ", ".join(["%s"] * len(paths))
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT sk, data FROM `{_table_name(entity)}` "
            f"WHERE pk=%s AND JSON_CONTAINS_PATH(data, 'one', {placeholders})",
            (pk,) + tuple(paths),
        )
        rows = cur.fetchall()
    return [(r["sk"], json.loads(r["data"])) for r in rows]


def _query(entity: str, pk: str) -> list[dict]:
    return [data for _sk, data in _query_rows(entity, pk)]


def _scan(entity: str, id_field: str | None = None) -> list[dict]:
    conn = _conn()
    with conn.cursor() as cur:
        cols = "pk, data" if id_field else "data"
        cur.execute(f"SELECT {cols} FROM `{_table_name(entity)}`")
        rows = cur.fetchall()
    out: list[dict] = []
    for r in rows:
        d = json.loads(r["data"])
        if id_field:
            d[id_field] = r["pk"]
        out.append(d)
    return out


def _now_iso_utc() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def _descriptor_entities_across_projects() -> set:
    import occupation
    out: set = set()
    try:
        projects = _scan("projects", id_field="project_id")
    except Exception:
        return out
    for proj in projects:
        try:
            for coll, s in occupation.target_decomposition(proj).items():
                if coll not in TABLES:
                    out.add(coll)
                for arm in s.get("arms", ()):
                    if arm not in TABLES:
                        out.add(arm)
        except Exception:
            continue
    return out


def create_mysql_tables() -> int:
    conn = _conn()
    created = 0
    descriptor_entities = _descriptor_entities_across_projects()
    for entity in (*ENTITIES, *sorted(descriptor_entities)):
        table = _table_name(entity)
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES LIKE %s", (table,))
            exists = cur.fetchone() is not None
            cur.execute(
                f"CREATE TABLE IF NOT EXISTS `{table}` ("
                f"  pk   VARCHAR(191) NOT NULL,"
                f"  sk   VARCHAR(191) NOT NULL DEFAULT '',"
                f"  data JSON NOT NULL,"
                f"  PRIMARY KEY (pk, sk)"
                f") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
            )
        if not exists:
            created += 1
    try:
        _ENSURED_DESCRIPTOR_ENTITIES.update(
            e for e in _scan_materialized_entities() if e not in TABLES)
    except Exception:
        pass
    return created


def get_project(project_id: str) -> dict | None:
    return _get("projects", project_id)


_PROJECT_HEAVY_PATHS = (
    "$.milestones", "$.pushes", "$.deployments", "$.releases",
    "$.operations", "$.undertakings", "$.worktree_sessions", "$.invitations",
)


def get_project_meta(project_id: str) -> dict | None:
    paths = ", ".join(f"'{_p}'" for _p in _PROJECT_HEAVY_PATHS)
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT JSON_REMOVE(data, {paths}) AS data "
            f"FROM `{_table_name('projects')}` WHERE pk=%s AND sk=%s",
            (project_id, ""),
        )
        row = cur.fetchone()
    if not row or row.get("data") is None:
        return None
    return json.loads(row["data"])


def save_project(project_id: str, data: dict) -> None:
    item = {**data, "project_id": project_id}
    _put("projects", project_id, item)


def list_projects(user_id: str | None = None,
                  include_archived: bool = False) -> list[dict]:
    items = _scan("projects", id_field="project_id")
    _email_cache: dict[str, str] = {}

    def _resolve_owner_email(owner_uid: str) -> str:
        if not owner_uid:
            return ""
        if owner_uid in _email_cache:
            return _email_cache[owner_uid]
        try:
            owner_doc = get_user(owner_uid) or {}
            email = owner_doc.get("email") or ""
        except Exception:
            email = ""
        _email_cache[owner_uid] = email
        return email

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
        owner_uid = item.get("owner") or ""
        result.append({
            "project_id": item.get("project_id", ""),
            "name": item.get("name", ""),
            "objective": item.get("objective", ""),
            "archived": item.get("archived", False),
            "owner": owner_uid,
            "owner_email": _resolve_owner_email(owner_uid),
        })
    return result


_TICK_CANDIDATE_PATHS = (
    "$**.deadline",
    "$**.target_date",
    "$.operations[*].meta.server_tick",
)


def list_tick_candidate_project_ids() -> list[str]:
    placeholders = ", ".join(["%s"] * len(_TICK_CANDIDATE_PATHS))
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT pk FROM `{_table_name('projects')}` "
            f"WHERE sk=%s AND JSON_CONTAINS_PATH(data, 'one', {placeholders})",
            ("",) + _TICK_CANDIDATE_PATHS,
        )
        rows = cur.fetchall()
    return [r["pk"] for r in rows if r.get("pk")]


def list_all_projects() -> list[dict]:
    import occupation
    items = _scan("projects", id_field="project_id")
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
    for entity in _SUBCOLLECTION_SK_NAMES:
        _delete_all(entity, project_id)
    _delete("projects", project_id)
    return True


SCHEMA_V3_ENTRY = 3


def _v3_sig(data: dict) -> str:
    import hashlib
    return hashlib.md5(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _v3_entry_sort_key(entry: dict) -> tuple:
    ts = entry.get("created_at", "") or ""
    eid = entry.get("id", "") or ""
    return (ts or "￿", eid)


def _v3_assemble(meta: dict, ms_rows: list[tuple[str, dict]],
                 entry_rows: list[tuple[str, dict]]) -> dict:
    result = {k: v for k, v in (meta or {}).items() if k != "milestones"}

    entries_by_ms: dict[str, list[dict]] = {}
    for sk, entry_data in entry_rows:
        ms_id, _, _entry_id = sk.partition("#")
        if not ms_id:
            continue
        entries_by_ms.setdefault(ms_id, []).append(entry_data)

    milestones = []
    for ms_id, ms_data in ms_rows:
        ms_dict = dict(ms_data or {})
        ms_dict.pop("entries", None)
        ms_children = entries_by_ms.get(ms_id, [])
        ms_children.sort(key=_v3_entry_sort_key)
        ms_dict["entries"] = ms_children
        milestones.append(ms_dict)

    def _ms_key(ms: dict):
        import re
        mid = str(ms.get("id", ""))
        m = re.match(r"ms-(\d+)$", mid)
        return (0, int(m.group(1))) if m else (1, mid)

    milestones.sort(key=_ms_key)
    result["milestones"] = milestones
    return result


def _v3_decompose(data: dict) -> tuple[dict, dict, dict]:
    meta = {k: v for k, v in (data or {}).items() if k != "milestones"}
    meta["schema_version"] = SCHEMA_V3_ENTRY

    ms_map: dict = {}
    entry_map: dict = {}
    for ms in (data or {}).get("milestones", []) or []:
        ms_id = ms.get("id", "")
        if not ms_id:
            continue
        ms_meta = {k: v for k, v in ms.items() if k != "entries"}
        ms_map[ms_id] = ms_meta
        for entry in ms.get("entries", []) or []:
            entry_id = entry.get("id", "")
            if not entry_id:
                continue
            sk = f"{ms_id}#{entry_id}"
            entry_map[sk] = dict(entry)
    return meta, ms_map, entry_map


_ALWAYS_EMIT_COLLECTIONS = {"milestones"}


def _target_sort_key(collection: str, target: dict):
    import re
    tid = str(target.get("id", ""))
    if collection == "milestones":
        m = re.match(r"ms-(\d+)$", tid)
        return (0, int(m.group(1)), "") if m else (1, 0, tid)
    return (0, target.get("created_at", "") or "￿", tid)


_ENSURED_DESCRIPTOR_ENTITIES: set = set()


def _known_entities() -> set:
    return set(TABLES) | _ENSURED_DESCRIPTOR_ENTITIES


def _intern_descriptor_entity(entity: str) -> None:
    _ENSURED_DESCRIPTOR_ENTITIES.add(entity)


def _table_exists(entity: str) -> bool:
    try:
        name = _generic_table_name(entity)
    except KeyError:
        return False
    try:
        conn = _conn()
    except Exception:
        return False
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE %s", (name,))
        return cur.fetchone() is not None


def _entity_materialized(entity: str) -> bool:
    if entity in TABLES or entity in _ENSURED_DESCRIPTOR_ENTITIES:
        return True
    if _table_exists(entity):
        _intern_descriptor_entity(entity)
        return True
    return False


def _scan_materialized_entities() -> set:
    conn = _conn()
    prefix = f"{TABLE_PREFIX}_"
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE %s", (f"{prefix}%",))
        rows = cur.fetchall()
    out: set = set()
    for r in rows:
        vals = list(r.values()) if isinstance(r, dict) else list(r)
        name = vals[0] if vals else ""
        if isinstance(name, str) and name.startswith(prefix):
            out.add(name[len(prefix):])
    return out


def _generic_table_name(entity: str) -> str:
    if not entity or not entity.replace("_", "").isalnum():
        raise KeyError(f"unsafe entity {entity!r}")
    return TABLES.get(entity) or f"{TABLE_PREFIX}_{entity}"


def _create_generic_table(entity: str) -> None:
    conn = _conn()
    if hasattr(conn, "get_autocommit") and not conn.get_autocommit():
        raise RuntimeError(
            "_create_generic_table called inside a transaction; DDL implicitly "
            "commits in MySQL — call ensure_target_tables BEFORE "
            "conn.autocommit(False), never inside the FOR UPDATE block")
    with conn.cursor() as cur:
        cur.execute(
            f"CREATE TABLE IF NOT EXISTS `{_generic_table_name(entity)}` ("
            f"  pk   VARCHAR(191) NOT NULL,"
            f"  sk   VARCHAR(191) NOT NULL DEFAULT '',"
            f"  data JSON NOT NULL,"
            f"  PRIMARY KEY (pk, sk)"
            f") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )


def ensure_target_tables(data: dict | None) -> tuple:
    import occupation
    newly: list = []
    for coll, s in occupation.target_decomposition(data).items():
        for entity in (coll, *s.get("arms", ())):
            if entity in TABLES or entity in _ENSURED_DESCRIPTOR_ENTITIES:
                continue
            _create_generic_table(entity)
            _intern_descriptor_entity(entity)
            newly.append(entity)
    return tuple(newly)


def _server_decomposition(data: dict | None) -> dict:
    import occupation
    spec: dict = {}
    for coll, s in occupation.target_decomposition(data).items():
        if not _entity_materialized(coll):
            continue
        arms = tuple(a for a in s["arms"] if _entity_materialized(a))
        spec[coll] = {"id_field": s.get("id_field", "id"), "arms": arms}
    return spec


def _server_child_tables(spec: dict) -> tuple:
    seen: list = []
    for s in spec.values():
        for arm in s["arms"]:
            if arm not in seen:
                seen.append(arm)
    return tuple(seen)


def _spec_tables(spec: dict) -> set:
    return set(spec) | set(_server_child_tables(spec))


def decompose_project_targets(data: dict) -> tuple[dict, dict, dict]:
    colls = _server_decomposition(data)
    meta = {k: v for k, v in (data or {}).items() if k not in colls}
    meta["schema_version"] = SCHEMA_V3_ENTRY
    target_maps: dict = {}
    child_maps: dict = {}
    for coll, spec in colls.items():
        arms = spec["arms"]
        single = len(arms) == 1
        id_field = spec.get("id_field", "id")
        tmap: dict = {}
        for target in (data or {}).get(coll, []) or []:
            tid = target.get(id_field, "")
            if not tid:
                continue
            tmap[tid] = {k: v for k, v in target.items() if k not in arms}
            for arm in arms:
                for child in target.get(arm, []) or []:
                    cid = child.get("id", "")
                    if not cid:
                        continue
                    sk = f"{tid}#{cid}" if single else f"{tid}#{arm}#{cid}"
                    child_maps.setdefault(arm, {})[sk] = dict(child)
        target_maps[coll] = tmap
    return meta, target_maps, child_maps


def assemble_project_targets(meta: dict, target_maps: dict,
                             child_maps: dict) -> dict:
    colls = _server_decomposition(meta)
    result = {k: v for k, v in (meta or {}).items() if k not in colls}
    for coll, spec in colls.items():
        arms = spec["arms"]
        single = len(arms) == 1
        by_target_arm: dict = {}
        for arm in arms:
            for sk, child in (child_maps.get(arm, {}) or {}).items():
                if single:
                    tid, _, _cid = sk.partition("#")
                    a = arm
                else:
                    parts = sk.split("#", 2)
                    if len(parts) != 3:
                        continue
                    tid, a, _cid = parts
                by_target_arm.setdefault((tid, a), []).append(child)
        targets = []
        for tid, t_meta in (target_maps.get(coll, {}) or {}).items():
            t = {k: v for k, v in t_meta.items() if k not in arms}
            for arm in arms:
                kids = sorted(by_target_arm.get((tid, arm), []),
                              key=_v3_entry_sort_key)
                t[arm] = kids
            targets.append(t)
        targets.sort(key=lambda x, _c=coll: _target_sort_key(_c, x))
        if targets:
            result[coll] = targets
        elif meta and meta.get(coll):
            result[coll] = meta[coll]
        elif coll in _ALWAYS_EMIT_COLLECTIONS:
            result[coll] = targets
    return result


def _diff_map(old_map: dict, new_map: dict) -> tuple[dict, list]:
    upserts = {k: v for k, v in new_map.items()
               if k not in old_map or _v3_sig(old_map[k]) != _v3_sig(v)}
    deletes = [k for k in old_map if k not in new_map]
    return upserts, deletes


def _v3_plan_writes(before_by_table: dict, new_data: dict) -> tuple[dict, dict, dict]:
    meta, target_maps, child_maps = decompose_project_targets(new_data)
    new_by_table = {**target_maps, **child_maps}
    upserts: dict = {}
    deletes: dict = {}
    for table in set(before_by_table) | set(new_by_table):
        up, dl = _diff_map(before_by_table.get(table, {}), new_by_table.get(table, {}))
        if up:
            upserts[table] = up
        if dl:
            deletes[table] = dl
    return meta, upserts, deletes


def _v3_read_target_state(project_id: str) -> tuple | None:
    meta = _get("projects", project_id)
    if meta is None:
        return None
    spec = _server_decomposition(meta)
    target_maps = {coll: {sk: d for sk, d in _query_rows(coll, project_id)}
                   for coll in spec}
    child_maps = {table: {sk: d for sk, d in _query_rows(table, project_id)}
                  for table in _server_child_tables(spec)}
    return meta, target_maps, child_maps


def get_project_v3(project_id: str) -> dict | None:
    state = _v3_read_target_state(project_id)
    if state is None:
        return None
    meta, target_maps, child_maps = state
    return assemble_project_targets(meta, target_maps, child_maps)


def _deadline_json_paths() -> tuple:
    import deadline as _dl
    return tuple(f"$.{k}" for k in _dl.DEADLINE_KEYS)


def get_project_deadline_scope(project_id: str) -> dict | None:
    meta = _get("projects", project_id)
    if meta is None:
        return None
    if meta.get("schema_version") != SCHEMA_V3_ENTRY:
        return meta
    spec = _server_decomposition(meta)
    target_maps = {coll: {sk: d for sk, d in _query_rows(coll, project_id)}
                   for coll in spec}
    paths = _deadline_json_paths()
    child_maps = {
        table: {sk: d for sk, d in _query_rows_with_path(table, project_id, paths)}
        for table in _server_child_tables(spec)
    }
    return assemble_project_targets(meta, target_maps, child_maps)


def save_deadline_reminder_marks(project_id: str, marks: list,
                                 now_iso: str) -> int:
    import deadline as _dl
    import deadline_marks
    meta = _get("projects", project_id)
    if meta is None:
        return 0

    if meta.get("schema_version") != SCHEMA_V3_ENTRY:
        n = deadline_marks.stamp_whole_doc(meta, marks, now_iso)
        if n:
            _put("projects", project_id, {**meta, "project_id": project_id})
        return n

    spec = _server_decomposition(meta)
    stamped = 0
    for coll in spec:
        for tid, trow in _query_rows(coll, project_id):
            if _dl.stamp_marks([(deadline_marks.mark_key(tid, trow), trow)],
                               marks, now_iso):
                _put(coll, project_id, trow, sk=tid)
                stamped += 1
    paths = _deadline_json_paths()
    for table in _server_child_tables(spec):
        for sk, row in _query_rows_with_path(table, project_id, paths):
            if _dl.stamp_marks(
                    [(deadline_marks.mark_key(sk.split("#")[0], row), row)],
                    marks, now_iso):
                _put(table, project_id, row, sk=sk)
                stamped += 1
    return stamped


def save_project_v3(project_id: str, data: dict) -> None:
    ensure_target_tables(data)
    meta, target_maps, child_maps = decompose_project_targets(data)
    _put("projects", project_id, {**meta, "project_id": project_id})
    for coll, tmap in target_maps.items():
        for tid, tdata in tmap.items():
            _put(coll, project_id, tdata, sk=tid)
    for table, cmap in child_maps.items():
        for sk, cdata in cmap.items():
            _put(table, project_id, cdata, sk=sk)


def apply_project_op_v3(project_id: str, op) -> "any":
    ensure_target_tables(_get("projects", project_id))
    conn = _conn()
    conn.autocommit(False)
    try:
        before_by_table: dict = {}
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT data FROM `{_table_name('projects')}` "
                f"WHERE pk=%s AND sk='' FOR UPDATE",
                (project_id,),
            )
            row = cur.fetchone()
            if not row:
                raise LookupError(f"Project '{project_id}' not found")
            meta = json.loads(row["data"])

            spec = _server_decomposition(meta)
            target_colls = tuple(spec.keys())
            child_tables = _server_child_tables(spec)

            for t in (*target_colls, *child_tables):
                cur.execute(
                    f"SELECT sk, data FROM `{_table_name(t)}` WHERE pk=%s",
                    (project_id,),
                )
                before_by_table[t] = {
                    r["sk"]: json.loads(r["data"]) for r in cur.fetchall()
                }

        target_maps = {c: before_by_table.get(c, {}) for c in target_colls}
        child_maps = {t: before_by_table.get(t, {}) for t in child_tables}
        data = assemble_project_targets(meta, target_maps, child_maps)

        new_data, result = op(data)

        import core
        core.validate_project(new_data)

        new_meta, upserts, deletes = _v3_plan_writes(before_by_table, new_data)
        new_meta["project_id"] = project_id

        with conn.cursor() as cur:
            cur.execute(
                f"INSERT INTO `{_table_name('projects')}` (pk, sk, data) "
                f"VALUES (%s, %s, %s) "
                f"ON DUPLICATE KEY UPDATE data=VALUES(data)",
                (project_id, "", _dumps(new_meta)),
            )
            for table, up in upserts.items():
                for key, d in up.items():
                    cur.execute(
                        f"INSERT INTO `{_table_name(table)}` (pk, sk, data) "
                        f"VALUES (%s, %s, %s) "
                        f"ON DUPLICATE KEY UPDATE data=VALUES(data)",
                        (project_id, key, _dumps(d)),
                    )
            for table, dl in deletes.items():
                for key in dl:
                    cur.execute(
                        f"DELETE FROM `{_table_name(table)}` "
                        f"WHERE pk=%s AND sk=%s",
                        (project_id, key),
                    )

        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit(True)


def replace_project_v3(project_id: str, new_data: dict) -> None:
    ensure_target_tables(new_data)
    conn = _conn()
    conn.autocommit(False)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT data FROM `{_table_name('projects')}` "
                f"WHERE pk=%s AND sk='' FOR UPDATE",
                (project_id,),
            )
            _old_row = cur.fetchone()
            old_data = json.loads(_old_row["data"]) if _old_row else {}

            new_spec = _server_decomposition(new_data)
            old_spec = _server_decomposition(old_data)
            all_tables = _spec_tables(new_spec) | _spec_tables(old_spec)
            existing_sks: dict = {}
            for t in all_tables:
                cur.execute(
                    f"SELECT sk FROM `{_table_name(t)}` WHERE pk=%s",
                    (project_id,),
                )
                existing_sks[t] = {r["sk"] for r in cur.fetchall()}

            new_meta, target_maps, child_maps = decompose_project_targets(new_data)
            new_meta["project_id"] = project_id

            cur.execute(
                f"INSERT INTO `{_table_name('projects')}` (pk, sk, data) "
                f"VALUES (%s, %s, %s) "
                f"ON DUPLICATE KEY UPDATE data=VALUES(data)",
                (project_id, "", _dumps(new_meta)),
            )

            assert not (set(target_maps) & set(child_maps)), (
                "target_maps / child_maps key collision — a collection name equals a "
                "fat-arm name; the merged write view would silently drop one side")
            new_rows_by_table: dict = {**target_maps, **child_maps}
            for table in all_tables:
                rows = new_rows_by_table.get(table, {})
                for key, d in rows.items():
                    cur.execute(
                        f"INSERT INTO `{_table_name(table)}` (pk, sk, data) "
                        f"VALUES (%s, %s, %s) "
                        f"ON DUPLICATE KEY UPDATE data=VALUES(data)",
                        (project_id, key, _dumps(d)),
                    )
                for key in existing_sks.get(table, set()) - set(rows.keys()):
                    cur.execute(
                        f"DELETE FROM `{_table_name(table)}` "
                        f"WHERE pk=%s AND sk=%s",
                        (project_id, key),
                    )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit(True)


def get_user(user_id: str) -> dict | None:
    return _get("users", user_id)


def get_or_create_user(user_id: str, email: str) -> dict:
    import datetime
    existing = get_user(user_id)
    if existing:
        if existing.get("email") != email:
            existing["email"] = email
            _put("users", user_id, existing)
        return existing
    user_data = {
        "user_id": user_id,
        "email": email,
        "role": "user",
        "created_at": datetime.datetime.now().isoformat(),
    }
    _put("users", user_id, user_data)
    return user_data


def list_users() -> list[dict]:
    return _scan("users", id_field="user_id")


def update_user(user_id: str, updates: dict) -> bool:
    existing = get_user(user_id)
    if existing is None:
        return False
    if not updates:
        return True
    existing.update(updates)
    _put("users", user_id, existing)
    return True


def delete_user(user_id: str) -> bool:
    if get_user(user_id) is None:
        return False
    _delete("users", user_id)
    return True


def find_user_by_email(email: str) -> tuple[str, dict] | None:
    items = [it for it in _scan("users", id_field="user_id")
             if it.get("email") == email]
    if not items:
        return None
    user = items[0]
    return user.get("user_id", ""), user


def list_retros(project_id: str) -> list[dict]:
    items = _query("retros", project_id)
    items.sort(key=lambda it: it.get("week", ""), reverse=True)
    return items


def get_retro(project_id: str, week: str) -> dict | None:
    return _get("retros", project_id, sk=week)


def save_retro(project_id: str, week: str, content: str) -> None:
    import datetime
    _put("retros", project_id, {
        "project_id": project_id,
        "week": week,
        "content": content,
        "updated_at": datetime.datetime.now().isoformat(),
    }, sk=week)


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
    rows = _query_rows("documents", project_id)
    result = []
    for sk, data in rows:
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
            "doc_id": data.get("doc_id") or sk,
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
    return _get("documents", project_id, sk=doc_id)


def _last_revision_number(project_id: str, doc_id: str) -> int:
    prefix = f"{doc_id}#"
    last = 0
    for sk, it in _query_rows("document_revisions", project_id):
        if not sk.startswith(prefix):
            continue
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
        revision_id = f"{doc_id}#{next_rev:06d}"
        _put("document_revisions", project_id, {
            "project_id": project_id,
            "revision_id": revision_id,
            "doc_id": doc_id,
            "rev": next_rev,
            "content": existing.get("content", ""),
            "title": existing.get("title", ""),
            "ts": existing.get("updated_at", ""),
            "saved_by": existing.get("updated_by", "unknown"),
        }, sk=revision_id)

    _put("documents", project_id, data, sk=doc_id)
    return doc_id


def list_document_revisions(project_id: str, doc_id: str) -> list:
    prefix = f"{doc_id}#"
    items = [it for sk, it in _query_rows("document_revisions", project_id)
             if sk.startswith(prefix)]
    items.sort(key=lambda it: it.get("rev", 0), reverse=True)
    return [{"rev": it.get("rev"), "ts": it.get("ts"), "saved_by": it.get("saved_by")}
            for it in items]


def get_document_revision(project_id: str, doc_id: str, rev: int) -> dict | None:
    revision_id = f"{doc_id}#{int(rev):06d}"
    it = _get("document_revisions", project_id, sk=revision_id)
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
    existing = get_document(project_id, doc_id)
    if existing is None:
        return False
    existing["deleted"] = True
    existing["deleted_at"] = datetime.datetime.now().isoformat()
    existing["deleted_by"] = deleted_by
    for k in ("restored_at", "restored_by", "restore_reason"):
        existing.pop(k, None)
    if reason:
        existing["trash_reason"] = reason
    else:
        existing.pop("trash_reason", None)
    _put("documents", project_id, existing, sk=doc_id)
    return True


def sweep_trashed_documents(project_id: str, *, days: int = 30,
                            dry_run: bool = False) -> list[str]:
    import datetime
    cutoff_iso = (datetime.datetime.now()
                  - datetime.timedelta(days=max(1, days))).isoformat()
    purged: list[str] = []
    for it in _query("documents", project_id):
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
        prefix = f"{doc_id}#"
        for sk, _rev in _query_rows("document_revisions", project_id):
            if sk.startswith(prefix):
                _delete("document_revisions", project_id, sk=sk)
        _delete("documents", project_id, sk=doc_id)
    return purged


def list_active_claims(project_id: str) -> list[dict]:
    out: list[dict] = []
    for it in _query("active_claims", project_id):
        data = dict(it)
        data.setdefault("claim_id", data.pop("claim_id", "") or "")
        data.pop("project_id", None)
        out.append(data)
    out.sort(key=lambda r: r.get("issued_at") or "")
    return out


def get_active_claim(project_id: str, claim_id: str) -> dict | None:
    item = _get("active_claims", project_id, sk=claim_id)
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
    _put("active_claims", project_id, item, sk=claim_id)
    return claim_id


def delete_active_claim(project_id: str, claim_id: str) -> bool:
    if _get("active_claims", project_id, sk=claim_id) is None:
        return False
    _delete("active_claims", project_id, sk=claim_id)
    return True


def append_changelog(project_id: str, entry: dict) -> str:
    import datetime
    import secrets

    now = datetime.datetime.now(datetime.timezone.utc)
    change_id = now.strftime("%Y%m%dT%H%M%S.%f") + "-" + secrets.token_hex(2)

    payload = dict(entry)
    payload.setdefault("ts", now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))

    try:
        _put("changelog", project_id, payload, sk=change_id)
        return change_id
    except Exception:
        return ""


def list_changelog(project_id: str, *, since: str | None = None,
                   limit: int = 100) -> list[dict]:
    limit = max(1, min(500, int(limit)))
    ts_expr = "JSON_UNQUOTE(JSON_EXTRACT(data, '$.ts'))"
    where = ["pk=%s"]
    params: list = [project_id]
    if since:
        where.append(f"{ts_expr} > %s")
        params.append(since)
    params.append(int(limit))
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT sk, data FROM `{_table_name('changelog')}` "
            f"WHERE {' AND '.join(where)} "
            f"ORDER BY {ts_expr} DESC LIMIT %s",
            tuple(params),
        )
        fetched = cur.fetchall()
    rows = []
    for r in fetched:
        entry = dict(json.loads(r["data"]))
        entry["id"] = r["sk"]
        rows.append(entry)
    return rows


def add_note(project_id: str, note: dict) -> str:
    note_id = _generate_doc_id()
    _put("notes", project_id, dict(note), sk=note_id)
    return note_id


def list_notes(project_id: str) -> list[dict]:
    items = _query("notes", project_id)
    items.sort(key=lambda it: it.get("ts", ""))
    return items


def clear_notes(project_id: str) -> None:
    _delete_all("notes", project_id)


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
    _put("bus_events", project_id, item, sk=event_id)
    return event_id


def get_bus_cursor(project_id: str, recipient_id: str) -> dict:
    item = _get("bus_cursors", project_id, sk=recipient_id)
    if not item:
        return {}
    return {k: v for k, v in item.items() if k not in ("project_id", "cursor_id")}


def advance_bus_cursor(project_id: str, recipient_id: str,
                       last_seen_at: str) -> dict:
    existing = _get("bus_cursors", project_id, sk=recipient_id) or {}
    existing_seen = existing.get("last_seen_at", "")
    if existing_seen and last_seen_at <= existing_seen:
        return {k: v for k, v in existing.items()
                if k not in ("project_id", "cursor_id")}
    now = _now_iso_utc()
    merged = {
        **existing,
        "project_id": project_id,
        "cursor_id": recipient_id,
        "last_seen_at": last_seen_at,
        "updated_at": now,
    }
    _put("bus_cursors", project_id, merged, sk=recipient_id)
    return {"last_seen_at": last_seen_at, "updated_at": now}


def check_and_record_bus_nonce(project_id: str, nonce: str,
                               expires_at: str) -> bool:
    now = _now_iso_utc()
    return _insert_if_absent("bus_nonces", project_id, {
        "project_id": project_id,
        "nonce": nonce,
        "expires_at": expires_at,
        "recorded_at": now,
    }, sk=nonce)


def set_bus_event_receipt(project_id: str, event_id: str, stage: str,
                          recipient_session_id: str) -> dict | None:
    if stage not in ("delivered", "opened"):
        raise ValueError(f"set_bus_event_receipt: invalid stage {stage!r}")
    ts_field = f"{stage}_at"
    by_field = f"{stage}_by"

    existing = _get("bus_events", project_id, sk=event_id)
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
    now = _now_iso_utc()
    existing[ts_field] = now
    existing[by_field] = recipient_session_id
    _put("bus_events", project_id, existing, sk=event_id)
    return {
        "event_id": event_id,
        "stage": stage,
        "timestamp": now,
        "by": recipient_session_id,
        "already_set": False,
    }


def find_bus_event(project_id: str, event_id: str) -> dict | None:
    return _get("bus_events", project_id, sk=event_id)


def append_bus_audit(project_id: str, record: dict) -> str:
    audit_id = _mint_timestamp_id()
    _put("bus_audit", project_id,
         {**record, "project_id": project_id, "audit_id": audit_id},
         sk=audit_id)
    return audit_id


def list_bus_audit(project_id: str, *, since: str = "",
                   limit: int = 100) -> list[dict]:
    items = _query("bus_audit", project_id)
    if since:
        items = [it for it in items if it.get("received_at", "") > since]
    items.sort(key=lambda it: it.get("received_at", ""))
    if limit:
        items = items[:limit]
    return items


def find_bus_event_by_client_id(project_id: str, client_event_id: str,
                                channel: str = "") -> dict | None:
    if not client_event_id:
        return None
    where = ["pk=%s",
             "JSON_UNQUOTE(JSON_EXTRACT(data, '$.client_event_id')) = %s"]
    params: list = [project_id, client_event_id]
    if channel:
        where.append("JSON_UNQUOTE(JSON_EXTRACT(data, '$.channel')) = %s")
        params.append(channel)
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT data FROM `{_table_name('bus_events')}` "
            f"WHERE {' AND '.join(where)} ORDER BY sk DESC LIMIT 1",
            tuple(params),
        )
        row = cur.fetchone()
    if not row or row.get("data") is None:
        return None
    return json.loads(row["data"])


def list_bus_events(project_id: str, since: str = "", channel: str = "",
                    limit: int = 100) -> list[dict]:
    where = ["pk=%s"]
    params: list = [project_id]
    if since:
        where.append("JSON_UNQUOTE(JSON_EXTRACT(data, '$.created_at')) > %s")
        params.append(since)
    if channel:
        where.append("JSON_UNQUOTE(JSON_EXTRACT(data, '$.channel')) = %s")
        params.append(channel)
    sql = (
        f"SELECT data FROM `{_table_name('bus_events')}` "
        f"WHERE {' AND '.join(where)} "
        f"ORDER BY JSON_UNQUOTE(JSON_EXTRACT(data, '$.created_at'))"
    )
    if limit:
        sql += " LIMIT %s"
        params.append(int(limit))
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(sql, tuple(params))
        rows = cur.fetchall()
    return [json.loads(r["data"]) for r in rows]


_BUS_EVENT_APPROVAL_STATUSES = ("pending", "approved", "denied", "auto")


def get_bus_event_approval(project_id: str, event_id: str) -> dict | None:
    item = _get("bus_event_approvals", project_id, sk=event_id)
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
    existing = _get("bus_event_approvals", project_id, sk=event_id) or {}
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
    _put("bus_event_approvals", project_id, item, sk=event_id)
    return {k: v for k, v in item.items() if k != "project_id"}


def list_pending_approvals(project_id: str, *,
                           receiver_user_id: str | None = None,
                           limit: int = 100) -> list[dict]:
    rows = []
    for it in _query("bus_event_approvals", project_id):
        if it.get("approval_status") != "pending":
            continue
        rows.append({k: v for k, v in it.items() if k != "project_id"})
    rows.sort(key=lambda it: it.get("created_at", ""))
    if receiver_user_id:
        rows = [r for r in rows if r.get("receiver_user_id") == receiver_user_id]
    if limit:
        rows = rows[:limit]
    return rows


def list_decided_approvals(project_id: str, *, limit: int = 50) -> list[dict]:
    rows = []
    for it in _query("bus_event_approvals", project_id):
        if it.get("approval_status") not in ("approved", "denied"):
            continue
        rows.append({k: v for k, v in it.items() if k != "project_id"})
    rows.sort(
        key=lambda r: r.get("decision_at") or r.get("created_at") or "",
        reverse=True,
    )
    if limit:
        rows = rows[:limit]
    return rows


def save_machine_key(project_id: str, record: dict) -> dict:
    item = {**record, "project_id": project_id}
    _put("machine_keys", project_id, item, sk=record["key_id"])
    return record


def get_machine_key(project_id: str, key_id: str) -> dict | None:
    item = _get("machine_keys", project_id, sk=key_id)
    if not item:
        return None
    return dict(item)


def list_machine_keys(project_id: str) -> list[dict]:
    rows = [dict(it) for it in _query("machine_keys", project_id)]
    rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return rows


def revoke_machine_key(project_id: str, key_id: str,
                       revoked_at: str) -> dict | None:
    item = _get("machine_keys", project_id, sk=key_id)
    if not item:
        return None
    if item.get("revoked_at"):
        return dict(item)
    item["revoked_at"] = revoked_at
    _put("machine_keys", project_id, item, sk=key_id)
    return dict(item)


def claim_operation_fire_if_new(project_id: str, op_id: str, period: str,
                                session_id: str) -> dict:
    fire_key = f"{op_id}_{period}"
    record = {
        "project_id": project_id,
        "op_id": op_id,
        "period": period,
        "session_id": session_id,
        "claimed_at": _now_iso_utc(),
    }
    created = _insert_if_absent("operation_fires", project_id, record, sk=fire_key)
    if created:
        return {"claimed": True, "claimed_by": session_id,
                "claimed_at": record["claimed_at"]}
    existing = _get("operation_fires", project_id, sk=fire_key) or {}
    return {
        "claimed": False,
        "claimed_by": existing.get("session_id", ""),
        "claimed_at": existing.get("claimed_at", ""),
    }


def upsert_session(project_id: str, session_id: str, data: dict) -> None:
    if not data:
        return
    existing = _get("sessions", project_id, sk=session_id) or {}
    merged = {**existing, **data, "project_id": project_id,
              "session_id": session_id}
    _put("sessions", project_id, merged, sk=session_id)


def stamp_session_actor_email(project_id: str, session_id: str,
                              email: str) -> None:
    if not email:
        return
    existing = _get("sessions", project_id, sk=session_id) or {}
    actor = existing.get("actor")
    if isinstance(actor, dict):
        actor = dict(actor)
        actor["email"] = email
    else:
        actor = {"email": email}
    existing["actor"] = actor
    existing["project_id"] = project_id
    existing["session_id"] = session_id
    _put("sessions", project_id, existing, sk=session_id)


def list_sessions(project_id: str) -> list[dict]:
    items = _query("sessions", project_id)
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
    now = _now_iso_utc()

    existing = _get("machines", user_id, sk=fingerprint_id)
    if existing:
        existing["last_seen_at"] = now
        _put("machines", user_id, existing, sk=fingerprint_id)
        return existing.get("machine_id", ""), False

    machine_id = f"mc-{secrets.token_hex(8)}"
    _put("machines", user_id, {
        "user_id": user_id,
        "fingerprint_id": fingerprint_id,
        "machine_id": machine_id,
        "fingerprint": fingerprint,
        "hostname": hostname or fingerprint,
        "agent": agent,
        "created_at": now,
        "last_seen_at": now,
    }, sk=fingerprint_id)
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
    now = _now_iso_utc()

    existing_lookup = _get("session_lookup", project_id, sk=lookup_key)
    if existing_lookup:
        sid = existing_lookup.get("session_id", "")
        if sid:
            existing_session = _get("sessions", project_id, sk=sid) or {}
            heartbeat_data = {
                "last_heartbeat_at": now,
                "machine_id": machine_id,
                "parent_pid": parent_pid,
                "cwd": cwd,
            }
            if metadata:
                heartbeat_data.update(metadata)
            merged = {**existing_session, **heartbeat_data,
                      "project_id": project_id, "session_id": sid}
            _put("sessions", project_id, merged, sk=sid)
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
    _put("sessions", project_id, session_data, sk=new_sid)
    _put("session_lookup", project_id, {
        "project_id": project_id,
        "lookup_key": lookup_key,
        "session_id": new_sid,
        "machine_id": machine_id,
        "parent_pid": parent_pid,
        "created_at": now,
    }, sk=lookup_key)
    return {
        "session_id": new_sid,
        "minted": True,
        "last_heartbeat_at": now,
        "created_at": now,
    }


def list_user_machines(user_id: str) -> list[dict]:
    return _query("machines", user_id)


def upsert_session_log(project_id: str, session_id: str, data: dict) -> None:
    if not data:
        return
    existing = _get("session_logs", project_id, sk=session_id) or {}
    merged = {**existing, **data, "project_id": project_id,
              "session_id": session_id}
    _put("session_logs", project_id, merged, sk=session_id)


def list_session_logs(project_id: str,
                      limit: int | None = None) -> list[dict]:
    items = _query("session_logs", project_id)
    items.sort(key=lambda it: it.get("last_aggregated_at", ""), reverse=True)
    if limit:
        items = items[:limit]
    return items


def get_session_log(project_id: str, session_id: str) -> dict | None:
    return _get("session_logs", project_id, sk=session_id)


def get_active_operation_envelope(project_id: str,
                                  op_id: str) -> dict | None:
    items = _query("operation_envelopes", project_id)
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

    for it in _query("operation_envelopes", project_id):
        if it.get("op_id") == op_id and it.get("status") == "active":
            it["status"] = "revoked"
            it["revoked_at"] = now
            it["revoked_by"] = created_by
            it["revoke_reason"] = "superseded by new approve"
            _put("operation_envelopes", project_id, it,
                 sk=it.get("envelope_id", ""))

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
    _put("operation_envelopes", project_id, new_doc, sk=nonce)
    return new_doc


def revoke_operation_envelope(project_id: str, envelope_id: str,
                              revoked_by: str, reason: str) -> dict | None:
    existing = _get("operation_envelopes", project_id, sk=envelope_id)
    if not existing:
        return None
    if existing.get("status") == "revoked":
        return existing
    now = _now_iso_utc()
    existing.update({
        "status": "revoked",
        "revoked_at": now,
        "revoked_by": revoked_by,
        "revoke_reason": reason,
    })
    _put("operation_envelopes", project_id, existing, sk=envelope_id)
    return existing


def list_operation_envelopes(project_id: str, op_id: str | None = None,
                             status: str | None = None) -> list[dict]:
    items = _query("operation_envelopes", project_id)
    if op_id:
        items = [it for it in items if it.get("op_id") == op_id]
    if status:
        items = [it for it in items if it.get("status") == status]
    items.sort(key=lambda d: d.get("created_at", ""), reverse=True)
    return items


def get_operation_envelope(project_id: str,
                           envelope_id: str) -> dict | None:
    return _get("operation_envelopes", project_id, sk=envelope_id)


def get_trek(trek_id: str) -> dict | None:
    return _get("treks", trek_id)
def list_treks(actor_id: str | None = None, *,
               status: str | None = None,
               include_archived: bool = False) -> list[dict]:
    items = _scan("treks", id_field="trek_id")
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
    return _get("organizations", org_id)


def save_org(org_id: str, data: dict) -> None:
    item = {**data, "org_id": org_id}
    _put("organizations", org_id, item)


def list_orgs_for_user(user_id: str | None = None) -> list[dict]:
    items = _scan("organizations")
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
    _delete("organizations", org_id)
    return True


def master_get(entity: str, pk: str) -> dict | None:
    return _get(entity, pk)


def master_put(entity: str, pk: str, data: dict) -> None:
    _put(entity, pk, data)


def master_scan(entity: str) -> list[dict]:
    return _scan(entity)


def _mint_trek_log_id() -> str:
    import secrets as _secrets
    return f"log-{_secrets.token_hex(8)}"
def list_trek_logs(trek_id: str, *, limit: int = 100,
                   since: str = "") -> list[dict]:
    rows = _query("trek_logs", trek_id)
    if since:
        rows = [r for r in rows if (r.get("created_at") or "") > since]
    rows.sort(key=lambda r: (r.get("created_at", ""), r.get("log_id", "")))
    if limit and limit > 0:
        rows = rows[:limit]
    return rows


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
        _dup = find_duplicate_completion(_query("decision_events", project_id), data or {})
        if _dup:
            return str(_dup.get("decision_id") or "")
    payload = dict(data or {})
    decision_id = payload.get("decision_id") or _mint_decision_event_id()
    payload["decision_id"] = decision_id
    payload.setdefault("created_at", _now_iso_utc())
    _put("decision_events", project_id, payload, sk=decision_id)
    return decision_id


def list_decision_events(project_id: str, *, kind: str = "", limit: int = 100,
                         since: str = "", session: str = "",
                         target: str = "", exclude_kinds=None) -> list[dict]:
    from decision_event import mysql_window_sql, window_decision_events
    tail, params = mysql_window_sql(
        kind=kind, limit=limit, since=since, session=session, target=target,
        exclude_kinds=exclude_kinds)
    sql = (f"SELECT sk, data FROM `{_table_name('decision_events')}` "
           f"WHERE pk=%s{tail}")
    conn = _conn()
    with conn.cursor() as cur:
        cur.execute(sql, tuple([project_id] + params))
        rows = cur.fetchall()
    fetched = [json.loads(r["data"]) for r in reversed(rows)]
    return window_decision_events(
        fetched, kind=kind, limit=limit, since=since, session=session,
        target=target, exclude_kinds=exclude_kinds)
