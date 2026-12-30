from __future__ import annotations

import re

from code_graph import CodeGraph, Edge, Node

_ROW_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|([^|]*)\|([^|]*)\|([^|]*)\|(.*)$")
_CONFORMS_HEADER_RE = re.compile(r"^##\s+.*変更不要")
_SECTION_RE = re.compile(r"§\s*(\d+[a-z]?)")
_FILE_WEDGE_RE = re.compile(r"`file:([^`]+)`")
_ANY_WEDGE_RE = re.compile(r"`(?:cli|api|skill|file):[^`]+`")


def governs_from_note(note: str) -> str:
    seen: list[str] = []
    for m in _SECTION_RE.findall(note or ""):
        tok = "§" + m
        if tok not in seen:
            seen.append(tok)
    return ",".join(seen)


def _norm_axes(axes: str) -> str:
    return ",".join(t.strip() for t in (axes or "").split(",") if t.strip())


def nodes_from_inventory(markdown: str) -> list[Node]:
    nodes: list[Node] = []
    seen_paths: set[str] = set()
    lines = markdown.splitlines()

    conforms_start = None
    for i, line in enumerate(lines):
        if _CONFORMS_HEADER_RE.match(line.strip()):
            conforms_start = i
            break
    table_lines = lines if conforms_start is None else lines[:conforms_start]

    for line in table_lines:
        m = _ROW_RE.match(line)
        if not m:
            continue
        path, _sev, axes, _verdict, note = (g.strip() for g in m.groups())
        if path in seen_paths:
            continue
        seen_paths.add(path)
        nodes.append(Node(
            id=path, path=path, seam=_norm_axes(axes),
            governs=governs_from_note(note),
        ))

    if conforms_start is not None:
        tail = "\n".join(lines[conforms_start:])
        for path in re.findall(r"`([^`]+)`", tail):
            path = path.strip()
            if path and path not in seen_paths:
                seen_paths.add(path)
                nodes.append(Node(id=path, path=path))

    return nodes


def roles_from_app_map(text: str) -> dict[str, str]:
    roles: dict[str, str] = {}
    for line in (text or "").splitlines():
        paths = _FILE_WEDGE_RE.findall(line)
        if not paths:
            continue
        prose = _ANY_WEDGE_RE.sub("", line).strip()
        prose = prose.lstrip("-").strip()
        if not prose:
            continue
        for p in paths:
            roles.setdefault(p.strip(), prose)
    return roles


def add_shares_seam_edges(graph: CodeGraph) -> int:
    added = 0
    for seam in graph.seams():
        seam_node_id = seam_node(seam)
        graph.add_node(Node(id=seam_node_id, role=f"継ぎ目 (cluster): {seam}", seam=seam))
        for member in sorted(graph.nodes_in_seam(seam), key=lambda n: n.id):
            if member.id == seam_node_id:
                continue
            if graph.add_edge(Edge(src=member.id, dst=seam_node_id,
                                   type="shares-seam", label=seam)):
                added += 1
    return added


def seam_node(seam: str) -> str:
    return f"seam:{seam}"


def is_seam_node(node: Node) -> bool:
    return node.id.startswith("seam:") and not node.path


def build_seed_graph(inventory_markdown: str, app_map_text: str = "") -> CodeGraph:
    graph = CodeGraph()
    for node in nodes_from_inventory(inventory_markdown):
        graph.add_node(node)

    if app_map_text:
        roles = roles_from_app_map(app_map_text)
        for path, role in roles.items():
            existing = graph.get_node(path)
            if existing is not None and not existing.role:
                existing.role = role

    add_shares_seam_edges(graph)
    return graph
