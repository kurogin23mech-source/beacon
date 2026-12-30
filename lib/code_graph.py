from __future__ import annotations

from dataclasses import dataclass, field

import table_doc

NODE_CELL_KEYS = ("id", "path", "span", "role", "contract", "seam", "governs", "guard_test")

EDGE_PROVENANCE = {
    "depends-on": "machine",
    "shares-seam": "derived",
    "implements-contract": "curated",
    "surfaces-as": "machine",
}
EDGE_TYPES = tuple(EDGE_PROVENANCE)

UNDIRECTED_EDGE_TYPES = frozenset({"shares-seam", "implements-contract"})

EDGE_CELL_KEYS = ("src", "dst", "type", "provenance", "label")


class CodeGraphError(ValueError):
    pass


@dataclass
class Node:
    id: str
    path: str = ""
    span: str = ""
    role: str = ""
    contract: str = ""
    seam: str = ""
    governs: str = ""
    guard_test: str = ""

    def cells(self) -> dict:
        return {
            "id": self.id, "path": self.path, "span": self.span,
            "role": self.role, "contract": self.contract, "seam": self.seam,
            "governs": self.governs, "guard_test": self.guard_test,
        }

    @classmethod
    def from_cells(cls, cells: dict) -> "Node":
        return cls(**{k: (cells.get(k) or "") for k in NODE_CELL_KEYS})

    def seams(self) -> list[str]:
        return _split_csv(self.seam)


@dataclass
class Edge:
    src: str
    dst: str
    type: str
    provenance: str = ""
    label: str = ""

    def __post_init__(self):
        if not self.provenance:
            self.provenance = EDGE_PROVENANCE.get(self.type, "")

    def cells(self) -> dict:
        return {"src": self.src, "dst": self.dst, "type": self.type,
                "provenance": self.provenance, "label": self.label}

    @classmethod
    def from_cells(cls, cells: dict) -> "Edge":
        return cls(src=cells.get("src") or "", dst=cells.get("dst") or "",
                   type=cells.get("type") or "", provenance=cells.get("provenance") or "",
                   label=cells.get("label") or "")

    def key(self) -> tuple:
        if self.type in UNDIRECTED_EDGE_TYPES:
            a, b = sorted((self.src, self.dst))
            return (self.type, a, b, self.label)
        return (self.type, self.src, self.dst, self.label)


def validate_node(node: Node) -> None:
    if not (node.id or "").strip():
        raise CodeGraphError("node.id は必須です")


def validate_edge(edge: Edge) -> None:
    if edge.type not in EDGE_PROVENANCE:
        raise CodeGraphError(
            f"未知の edge type: {edge.type!r} (定義済: {', '.join(EDGE_TYPES)})")
    if not (edge.src or "").strip() or not (edge.dst or "").strip():
        raise CodeGraphError("edge の src / dst は必須です")
    if edge.src == edge.dst:
        raise CodeGraphError(f"自己ループは許可されません: {edge.src}")


class CodeGraph:
    def __init__(self):
        self._nodes: dict[str, Node] = {}
        self._edges: list[Edge] = []
        self._edge_keys: set[tuple] = set()

    def add_node(self, node: Node) -> None:
        validate_node(node)
        existing = self._nodes.get(node.id)
        if existing is None:
            self._nodes[node.id] = node
            return
        for k in ("path", "span", "role", "contract", "guard_test"):
            v = getattr(node, k)
            if v:
                setattr(existing, k, v)
        existing.seam = _merge_csv(existing.seam, node.seam)
        existing.governs = _merge_csv(existing.governs, node.governs)

    def add_edge(self, edge: Edge) -> bool:
        validate_edge(edge)
        k = edge.key()
        if k in self._edge_keys:
            return False
        self._edge_keys.add(k)
        self._edges.append(edge)
        return True

    def nodes(self) -> list[Node]:
        return list(self._nodes.values())

    def edges(self) -> list[Edge]:
        return list(self._edges)

    def has_node(self, node_id: str) -> bool:
        return node_id in self._nodes

    def get_node(self, node_id: str) -> Node | None:
        return self._nodes.get(node_id)

    def neighbors(self, node_id: str, *, edge_type: str | None = None) -> list[tuple[str, Edge]]:
        out: list[tuple[str, Edge]] = []
        for e in self._edges:
            if edge_type is not None and e.type != edge_type:
                continue
            if e.src == node_id:
                out.append((e.dst, e))
            elif e.dst == node_id and e.type in UNDIRECTED_EDGE_TYPES:
                out.append((e.src, e))
        return out

    def predecessors(self, node_id: str, *, edge_type: str | None = None) -> list[tuple[str, Edge]]:
        out: list[tuple[str, Edge]] = []
        for e in self._edges:
            if edge_type is not None and e.type != edge_type:
                continue
            if e.dst == node_id:
                out.append((e.src, e))
        return out

    def nodes_in_seam(self, seam: str) -> list[Node]:
        return [n for n in self._nodes.values() if seam in n.seams()]

    def seams(self) -> list[str]:
        found: set[str] = set()
        for n in self._nodes.values():
            found.update(n.seams())
        return sorted(found)

    def to_node_table(self) -> dict:
        table = table_doc.new_table(_node_columns())
        for node in self._nodes.values():
            table_doc.add_row(table, node.cells(), actor="code-graph", at="")
        return table

    def to_edge_table(self) -> dict:
        table = table_doc.new_table(_edge_columns())
        for edge in self._edges:
            table_doc.add_row(table, edge.cells(), actor="code-graph", at="")
        return table

    @classmethod
    def from_tables(cls, node_table: dict, edge_table: dict | None = None) -> "CodeGraph":
        g = cls()
        for row in table_doc.active_rows(node_table or {"rows": []}):
            g.add_node(Node.from_cells(row.get("cells", {})))
        if edge_table:
            for row in table_doc.active_rows(edge_table):
                g.add_edge(Edge.from_cells(row.get("cells", {})))
        return g


def _node_columns() -> list[dict]:
    return [{"key": k, "label": k, "type": "text"} for k in NODE_CELL_KEYS]


def _edge_columns() -> list[dict]:
    return [{"key": k, "label": k, "type": "text"} for k in EDGE_CELL_KEYS]


def _split_csv(value: str) -> list[str]:
    return [tok.strip() for tok in (value or "").split(",") if tok.strip()]


def _merge_csv(a: str, b: str) -> str:
    seen: list[str] = []
    for tok in _split_csv(a) + _split_csv(b):
        if tok not in seen:
            seen.append(tok)
    return ",".join(seen)
