#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import code_graph
import code_graph_query as query
import code_graph_store
import table_doc

LEDGER_DOC_ID = code_graph_store.LEDGER_DOC_ID
NODES_DOC_ID = code_graph_store.NODES_DOC_ID
EDGES_DOC_ID = code_graph_store.EDGES_DOC_ID


def _beacon_doc_show(doc_id: str) -> str:
    out = subprocess.run(["beacon", "doc", "show", doc_id],
                         capture_output=True, text=True, cwd=REPO)
    if out.returncode != 0:
        raise SystemExit(f"beacon doc show {doc_id} 失敗:\n{out.stderr}")
    return out.stdout


def ledger_cluster_axes(ledger_content: str) -> list[str]:
    model = table_doc.parse_table(ledger_content)
    axes: list[str] = []
    for row in table_doc.active_rows(model):
        axis = (row.get("cells", {}).get("axis") or "").strip()
        if axis and axis not in axes:
            axes.append(axis)
    return axes


def _load_graph() -> "code_graph.CodeGraph":
    nc = _beacon_doc_show(NODES_DOC_ID)
    ec = _beacon_doc_show(EDGES_DOC_ID)
    return code_graph.CodeGraph.from_tables(
        table_doc.parse_table(nc), table_doc.parse_table(ec))


def _render(report: dict) -> str:
    lines = [f"移行 cluster の navigate 疎通: {report['covered_count']}/{report['cluster_count']} covered"]
    for r in report["clusters"]:
        mark = "✅" if r["covered"] else "❌ (グラフ未収載)"
        lines.append(f"  {mark} {r['cluster']}: 所属 {r['member_count']} module "
                     f"(契約 {r['with_contract']} / guard test {r['with_guard_test']})")
    if report["all_covered"]:
        lines.append("→ 全 cluster が変更前に navigate で引ける (顧客結合 OK)。")
    else:
        lines.append("→ 未 cover の cluster はグラフがまだ載せていない移行顧客。seed を見直してください。")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify migration clusters are navigable.")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    axes = ledger_cluster_axes(_beacon_doc_show(LEDGER_DOC_ID))
    graph = _load_graph()
    report = query.seam_coverage(graph, axes)

    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json
          else _render(report))
    return 0 if report["all_covered"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
