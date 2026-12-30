#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import code_graph
import code_graph_query as query
import code_graph_store
import code_graph_zoom as zoom
import table_doc


def _beacon_doc_show(doc_id: str) -> str:
    out = subprocess.run(["beacon", "doc", "show", doc_id],
                         capture_output=True, text=True, cwd=REPO)
    if out.returncode != 0:
        raise SystemExit(f"beacon doc show {doc_id} 失敗:\n{out.stderr}")
    return out.stdout


def _load_graph(args) -> "code_graph.CodeGraph":
    if bool(args.nodes_file) != bool(args.edges_file):
        raise SystemExit("--nodes-file と --edges-file はペアで指定してください (片方だけは不可)")
    if args.nodes_file and args.edges_file:
        nc = open(args.nodes_file, encoding="utf-8").read()
        ec = open(args.edges_file, encoding="utf-8").read()
    else:
        nc = _beacon_doc_show(args.nodes_doc)
        ec = _beacon_doc_show(args.edges_doc)
    return code_graph.CodeGraph.from_tables(
        table_doc.parse_table(nc), table_doc.parse_table(ec))


def _render_seam(sub: dict) -> str:
    lines = [f"継ぎ目 (seam): {sub['seam']} — 所属 module {sub['member_count']}件"]
    for m in sub["members"]:
        lines.append(f"\n▸ {m['id']}")
        if m["role"]:
            lines.append(f"    役割: {m['role']}")
        if m["governs"]:
            lines.append(f"    統べる spine: {m['governs']}")
        lines.append(f"    契約: {m['contract'] or '(未記入 — curated 層は e-5542)'}")
        lines.append(f"    guard test: {m['guard_test'] or '(未紐付け)'}")
        if m["depends_on"]:
            lines.append(f"    依存する先 ({len(m['depends_on'])}): "
                         + ", ".join(m["depends_on"][:8])
                         + (" …" if len(m["depends_on"]) > 8 else ""))
        if m["depended_on_by"]:
            lines.append(f"    依存される元 ({len(m['depended_on_by'])}): "
                         + ", ".join(m["depended_on_by"][:8])
                         + (" …" if len(m["depended_on_by"]) > 8 else ""))
        if m.get("surfaces_as"):
            lines.append(f"    露出する入口 ({len(m['surfaces_as'])}): "
                         + ", ".join(m["surfaces_as"][:6])
                         + (" …" if len(m["surfaces_as"]) > 6 else ""))
    lines.append(f"\n内側で閉じる依存: {len(sub['internal_dependencies'])}件 / "
                 f"継ぎ目をまたぐ依存 (伝播境界): {len(sub['boundary_dependencies'])}件")
    return "\n".join(lines)


def _render_zoom(z: dict) -> str:
    if not z.get("found"):
        return f"zoom できません (module でない/構文エラー): {z['module']}"
    lines = [f"zoom: {z['module']} — {z['line_count']}行 / {z['symbol_count']} symbol"]
    for s in z["symbols"]:
        head = f"  [{s['kind']}] {s['name']}  (L{s['lineno']}-{s['end_lineno']})"
        lines.append(head)
        if s["doc"]:
            lines.append(f"      {s['doc']}")
        if s["depends_on"]:
            lines.append(f"      依存: {', '.join(s['depends_on'][:8])}"
                         + (" …" if len(s["depends_on"]) > 8 else ""))
    return "\n".join(lines)


def _render_module(view: dict) -> str:
    if not view.get("found"):
        return f"module が見つかりません: {view['module']}"
    lines = [f"module: {view['id']}"]
    if view["role"]:
        lines.append(f"  役割: {view['role']}")
    lines.append(f"  所属継ぎ目: {', '.join(view['seams']) or '(なし)'}")
    lines.append(f"  統べる spine: {view['governs'] or '(なし)'}")
    lines.append(f"  契約: {view['contract'] or '(未記入)'}")
    lines.append(f"  guard test: {view['guard_test'] or '(未紐付け)'}")
    lines.append(f"  依存する先 ({len(view['depends_on'])}): "
                 + (", ".join(view["depends_on"]) or "(なし)"))
    lines.append(f"  依存される元 ({len(view['depended_on_by'])}): "
                 + (", ".join(view["depended_on_by"]) or "(なし)"))
    if view.get("surfaces_as"):
        lines.append(f"  露出する入口 ({len(view['surfaces_as'])}): "
                     + ", ".join(view["surfaces_as"][:10])
                     + (" …" if len(view["surfaces_as"]) > 10 else ""))
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Navigate the code-understanding graph.")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--seam", help="継ぎ目 (cluster) を指定してその部分グラフを引く")
    mode.add_argument("--module", help="module を起点に近傍を引く")
    mode.add_argument("--zoom", metavar="MODULE",
                      help="巨大 module を function 粒度へ動的 zoom する (非格納・その場計算)")
    mode.add_argument("--list-seams", action="store_true", help="継ぎ目の一覧を出す")
    ap.add_argument("--nodes-file", metavar="PATH", help="nodes table-doc ファイル")
    ap.add_argument("--edges-file", metavar="PATH", help="edges table-doc ファイル")
    ap.add_argument("--nodes-doc", default=code_graph_store.NODES_DOC_ID)
    ap.add_argument("--edges-doc", default=code_graph_store.EDGES_DOC_ID)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.zoom:
        z = zoom.zoom_module(REPO, args.zoom)
        print(json.dumps(z, ensure_ascii=False, indent=2) if args.json
              else _render_zoom(z))
        return 0 if z.get("found") else 1

    graph = _load_graph(args)

    if args.list_seams:
        seams = graph.seams()
        print(json.dumps(seams, ensure_ascii=False) if args.json
              else "継ぎ目一覧:\n" + "\n".join(f"  - {s}" for s in seams))
        return 0

    if args.seam:
        result = query.subgraph_for_seam(graph, args.seam)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif result["member_count"] == 0:
            print(f"継ぎ目 '{result['seam']}' に所属 module がありません。"
                  f"登録済み継ぎ目: {', '.join(graph.seams()) or '(なし)'}")
        else:
            print(_render_seam(result))
        return 0 if result["member_count"] else 1

    view = query.neighborhood_for_module(graph, args.module)
    print(json.dumps(view, ensure_ascii=False, indent=2) if args.json
          else _render_module(view))
    return 0 if view.get("found") else 1


if __name__ == "__main__":
    raise SystemExit(main())
