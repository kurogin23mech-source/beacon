from __future__ import annotations

import table_doc

CURATED_KEYS = ("role", "contract", "guard_test")


class CurateError(ValueError):
    pass


def _find_row_id(node_table: dict, module_id: str) -> str | None:
    for row in table_doc.active_rows(node_table):
        if (row.get("cells", {}).get("id") or "") == module_id:
            return row.get("id")
    return None


def set_curated(node_table: dict, module_id: str, updates: dict, *,
                actor: str, at: str) -> list[str]:
    unknown = set(updates) - set(CURATED_KEYS)
    if unknown:
        raise CurateError(
            f"curated 層で書けないセルです: {', '.join(sorted(unknown))} "
            f"(書けるのは {', '.join(CURATED_KEYS)} のみ。seam/depends-on は機械層)")

    row_id = _find_row_id(node_table, module_id)
    if row_id is None:
        raise CurateError(f"node 表に module がありません: {module_id}")

    row = table_doc.get_row(node_table, row_id)
    current = row.get("cells", {})
    changed: list[str] = []
    for key, value in updates.items():
        value = value or ""
        if (current.get(key) or "") == value:
            continue
        table_doc.set_cell(node_table, row_id, key, value, actor=actor, at=at)
        changed.append(key)
    return changed


def overlay_curated(graph, existing_node_table: dict) -> int:
    changed = 0
    for row in table_doc.active_rows(existing_node_table):
        cells = row.get("cells", {})
        module_id = cells.get("id") or ""
        node = graph.get_node(module_id)
        if node is None:
            continue
        touched = False
        for key in CURATED_KEYS:
            value = cells.get(key) or ""
            if value and getattr(node, key) != value:
                setattr(node, key, value)
                touched = True
        if touched:
            changed += 1
    return changed


def curated_view(node_table: dict, module_id: str) -> dict:
    row_id = _find_row_id(node_table, module_id)
    if row_id is None:
        raise CurateError(f"node 表に module がありません: {module_id}")
    cells = table_doc.get_row(node_table, row_id).get("cells", {})
    return {
        "id": module_id,
        "role": cells.get("role", ""),
        "contract": cells.get("contract", ""),
        "guard_test": cells.get("guard_test", ""),
        "seam": cells.get("seam", ""),
        "governs": cells.get("governs", ""),
    }
