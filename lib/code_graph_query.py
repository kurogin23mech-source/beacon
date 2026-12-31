from __future__ import annotations

from code_graph import CodeGraph, Node


def _normalize_seam(seam: str) -> str:
    return seam[len("seam:"):] if seam.startswith("seam:") else seam


def _is_module(node: Node) -> bool:
    return "/" in node.id


def _member_view(graph: CodeGraph, node: Node) -> dict:
    depends_on = sorted(
        dst for dst, _ in graph.neighbors(node.id, edge_type="depends-on"))
    depended_on_by = sorted(
        src for src, _ in graph.predecessors(node.id, edge_type="depends-on"))
    surfaces_as = sorted(
        dst for dst, _ in graph.neighbors(node.id, edge_type="surfaces-as"))
    return {
        "id": node.id,
        "path": node.path,
        "role": node.role,
        "contract": node.contract,
        "guard_test": node.guard_test,
        "governs": node.governs,
        "seams": node.seams(),
        "depends_on": depends_on,
        "depended_on_by": depended_on_by,
        "surfaces_as": surfaces_as,
    }


def subgraph_for_seam(graph: CodeGraph, seam: str) -> dict:
    seam = _normalize_seam(seam)
    members = sorted((n for n in graph.nodes_in_seam(seam) if _is_module(n)),
                     key=lambda n: n.id)
    member_ids = {n.id for n in members}
    member_views = [_member_view(graph, n) for n in members]

    internal: list[dict] = []
    boundary: list[dict] = []
    for e in graph.edges():
        if e.type != "depends-on":
            continue
        src_in, dst_in = e.src in member_ids, e.dst in member_ids
        if src_in and dst_in:
            internal.append({"src": e.src, "dst": e.dst})
        elif src_in or dst_in:
            boundary.append({"src": e.src, "dst": e.dst,
                             "direction": "out" if src_in else "in"})

    return {
        "seam": seam,
        "member_count": len(members),
        "members": member_views,
        "internal_dependencies": internal,
        "boundary_dependencies": boundary,
    }


def seam_coverage(graph: CodeGraph, cluster_names: list[str]) -> dict:
    rows = []
    for name in cluster_names:
        name = _normalize_seam(name)
        members = [n for n in graph.nodes_in_seam(name) if _is_module(n)]
        rows.append({
            "cluster": name,
            "covered": len(members) > 0,
            "member_count": len(members),
            "with_contract": sum(1 for n in members if n.contract),
            "with_guard_test": sum(1 for n in members if n.guard_test),
        })
    covered = sum(1 for r in rows if r["covered"])
    return {
        "clusters": rows,
        "cluster_count": len(rows),
        "covered_count": covered,
        "all_covered": covered == len(rows) and len(rows) > 0,
    }


def neighborhood_for_module(graph: CodeGraph, module_id: str) -> dict:
    node = graph.get_node(module_id)
    if node is None:
        return {"module": module_id, "found": False}
    view = _member_view(graph, node)
    view["found"] = True
    view["module"] = module_id
    return view
