#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob as globmod
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import code_graph
import code_graph_derive as derive
import code_graph_store
import table_doc

SKIP_EXIT = 3


def _is_beacon_source_project(repo: str) -> bool:
    return (os.path.isfile(os.path.join(repo, "lib", "commands.py"))
            and os.path.isdir(os.path.join(repo, "lib"))
            and bool(globmod.glob(os.path.join(repo, "server", "*.py"))))


FATAL_EXIT = 2


def _beacon_doc_show(doc_id: str) -> str:
    out = subprocess.run(["beacon", "doc", "show", doc_id],
                         capture_output=True, text=True, cwd=REPO)
    if out.returncode != 0:
        sys.stderr.write(f"fatal: beacon doc show {doc_id} 失敗:\n{out.stderr}\n")
        raise SystemExit(FATAL_EXIT)
    return out.stdout


def _load_graph(node_content: str, edge_content: str) -> "code_graph.CodeGraph":
    node_table = table_doc.parse_table(node_content)
    edge_table = table_doc.parse_table(edge_content)
    return code_graph.CodeGraph.from_tables(node_table, edge_table)


def _render(diff: dict) -> str:
    if diff["clean"]:
        c = diff["counts"]
        return (f"OK: drift 無し (module node {c['graph_module_nodes']} / "
                f"depends-on 辺 {c['graph_depends_on']} / "
                f"surfaces-as 辺 {c['graph_surfaces_as']})")
    lines = ["DRIFT: code-graph が現在ソースとズレています"]
    if diff["missing_nodes"]:
        lines.append(f"  書き漏れ module (ソースに在るが graph に無い) {len(diff['missing_nodes'])}件:")
        lines += [f"    + {m}" for m in diff["missing_nodes"][:20]]
    if diff["phantom_nodes"]:
        lines.append(f"  幽霊 module (graph に在るがソースに無い) {len(diff['phantom_nodes'])}件:")
        lines += [f"    - {m}" for m in diff["phantom_nodes"][:20]]
    if diff["missing_edges"]:
        lines.append(f"  書き漏れ depends-on 辺 {len(diff['missing_edges'])}件 (先頭のみ):")
        lines += [f"    + {s} -> {d}" for s, d in diff["missing_edges"][:20]]
    if diff["phantom_edges"]:
        lines.append(f"  幽霊 depends-on 辺 {len(diff['phantom_edges'])}件 (先頭のみ):")
        lines += [f"    - {s} -> {d}" for s, d in diff["phantom_edges"][:20]]
    if diff.get("missing_surfaces"):
        lines.append(f"  書き漏れ surfaces-as {len(diff['missing_surfaces'])}件 (先頭のみ):")
        lines += [f"    + {s} -> {d}" for s, d in diff["missing_surfaces"][:20]]
    if diff.get("phantom_surfaces"):
        lines.append(f"  幽霊 surfaces-as {len(diff['phantom_surfaces'])}件 (先頭のみ):")
        lines += [f"    - {s} -> {d}" for s, d in diff["phantom_surfaces"][:20]]
    lines.append("  → seeder を再実行 (scripts/seed-code-graph.py --derive --create) して"
                 "現在ソースに揃えてください。")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Check the code-graph for drift vs source.")
    ap.add_argument("--nodes-file", metavar="PATH", help="nodes table-doc ファイルを照合")
    ap.add_argument("--edges-file", metavar="PATH", help="edges table-doc ファイルを照合")
    ap.add_argument("--nodes-doc", default=None, help="nodes の doc id (live)")
    ap.add_argument("--edges-doc", default=None, help="edges の doc id (live)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not _is_beacon_source_project(REPO):
        msg = "SKIP: このプロジェクトは beacon 本体ではないため照合しません"
        print(json.dumps({"skipped": True}) if args.json else msg)
        return SKIP_EXIT

    if bool(args.nodes_file) != bool(args.edges_file):
        ap.error("--nodes-file と --edges-file はペアで指定してください (片方だけは不可)")
    if bool(args.nodes_doc) != bool(args.edges_doc):
        ap.error("--nodes-doc と --edges-doc はペアで指定してください (片方だけは不可)")

    try:
        if args.nodes_file and args.edges_file:
            node_content = open(args.nodes_file, encoding="utf-8").read()
            edge_content = open(args.edges_file, encoding="utf-8").read()
        else:
            nodes_doc = args.nodes_doc or code_graph_store.NODES_DOC_ID
            edges_doc = args.edges_doc or code_graph_store.EDGES_DOC_ID
            node_content = _beacon_doc_show(nodes_doc)
            edge_content = _beacon_doc_show(edges_doc)
    except OSError as exc:
        sys.stderr.write(f"fatal: ファイル読み込みに失敗: {exc}\n")
        return FATAL_EXIT

    try:
        graph = _load_graph(node_content, edge_content)
    except table_doc.TableDocError as exc:
        sys.stderr.write(f"fatal: table-doc の解析に失敗: {exc}\n")
        return FATAL_EXIT
    diff = derive.diff_against_source(graph, REPO)

    if args.json:
        print(json.dumps(diff, ensure_ascii=False, indent=2))
    else:
        print(_render(diff))
    return 0 if diff["clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
