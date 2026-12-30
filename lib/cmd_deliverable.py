import os
import sys
import json
import argparse

import occupation
import target_descriptor as _td
import deliverable_resolve as _dr
import deliverable_changelog as _dc
import deliverable_map as _dm
import deliverable_doc_sync as _dsync
from commands_shared import load_project, save_project


def _regenerate_map(data):
    try:
        _dsync.sync_application_map(data)
    except Exception as e:
        print(f"⚠ application-map の自動再生成に失敗しました "
              f"(成果ログは記帳済み、`beacon deliverable map` で確認可): {e}",
              file=sys.stderr)

_DOC_PREVIEW_CHARS = 280


def cmd_deliverable_list():
    resolve = os.environ.get("BEACON_RESOLVE", "") == "1"
    json_mode = os.environ.get("BEACON_JSON", "") == "1"
    data = load_project()

    if resolve:
        rows = _dr.resolve_project_deliverables(data)
        unresolved = [r for r in rows if not r.get("resolved", {}).get("found")]
    else:
        rows = occupation.project_deliverables(data)
        unresolved = []

    mode = "resolved" if resolve else "pointer"

    if json_mode:
        out = {"mode": mode, "items": rows}
        if resolve:
            out["all_resolved"] = not unresolved
            out["unresolved"] = [r.get("ref") or r.get("target_class", "?")
                                 for r in unresolved]
        print(json.dumps(out, ensure_ascii=False))
    elif not rows:
        print("(この project の採用クラスは deliverable を宣言していません)")
    else:
        _print_human(rows, resolve, mode)

    if resolve and unresolved:
        sys.exit(1 if len(unresolved) == len(rows) else 2)


def _print_human(rows, resolve, mode):
    tag = "RESOLVED" if resolve else "POINTER"
    for row in rows:
        tclass = row.get("target_class", "?")
        label = row.get("label") or row.get("kind", "?")
        projector = row.get("projector", "?")
        ref = row.get("ref", "")
        head = f"  [{tag}] [{tclass}] {label} (projector={projector}"
        head += f", ref={ref})" if ref else ")"
        print(head)
        if not resolve:
            continue
        r = row.get("resolved", {})
        if not r.get("found"):
            print(f"      ⚠ 未解決: {r.get('error', 'resolve failed')}",
                  file=sys.stderr)
            continue
        strategy = r.get("strategy")
        if strategy == _td.PROJECTOR_DOC:
            title = r.get("title", "")
            content = r.get("content", "") or ""
            print(f"      ✓ doc「{title}」 ({len(content)} 文字)")
            preview = content.strip().replace("\n", " ")
            if preview:
                shown = preview[:_DOC_PREVIEW_CHARS]
                ell = "…" if len(preview) > _DOC_PREVIEW_CHARS else ""
                print(f"        {shown}{ell}")
        elif strategy == _td.PROJECTOR_ROLLUP:
            total = r.get("count_total", 0)
            delivered = r.get("count_delivered", 0)
            print(f"      ✓ rollup: {delivered}/{total} delivered")
            labels = r.get("labels", [])
            if labels:
                joined = " / ".join(labels[:10])
                more = " …" if r.get("labels_truncated") or len(labels) > 10 else ""
                print(f"        {joined}{more}")
        else:
            print(f"      ✓ {strategy}")


def _tags_with_area(tags: list, area: str) -> list:
    out = list(tags or [])
    area = (area or "").strip()
    if area:
        out.insert(0, f"{_dc.AREA_TAG_PREFIX}{area}")
    return out


def _entry_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--title", required=True, help="読み手目線の成果名 (1 行)")
    ap.add_argument("--summary", required=True,
                    help="何ができる / 何が嬉しいか (map の表示本文)")
    ap.add_argument("--category", required=True,
                    help="束ねる軸の型トークン (dev の map では小節見出し)")
    ap.add_argument("--source-target", dest="source_target", default="root",
                    help="生んだ target の id (backfill は root)")
    ap.add_argument("--source-kind", dest="source_kind", default="root",
                    help="生んだ target の kind (milestone / root 等)")
    ap.add_argument("--ref", default="", help="詳細への drill-down pointer (任意)")
    ap.add_argument("--area", default="",
                    help="大節見出し (dev render の ## 見出し, 任意)")
    ap.add_argument("--tag", action="append", default=[], dest="tags",
                    help="追加タグ。楔は cli:/api:/skill:/file: 形式で (繰り返し可)")


def cmd_deliverable_add():
    ap = argparse.ArgumentParser(prog="beacon deliverable add", add_help=True)
    _entry_args(ap)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(sys.argv[2:])

    data = load_project()
    try:
        entry = _dc.append_deliverable(data, {
            "source": {"target_id": args.source_target, "kind": args.source_kind},
            "category": args.category,
            "title": args.title,
            "summary": args.summary,
            "ref": args.ref,
            "tags": _tags_with_area(args.tags, args.area),
        })
    except _dc.DeliverableValidationError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"type": "deliverable_add", "entry_id": entry["id"],
                           "source_target": args.source_target,
                           "category": args.category})
    _regenerate_map(data)
    if args.json:
        print(json.dumps(entry, ensure_ascii=False))
    else:
        print(f"✓ deliverable {entry['id']} を記帳: [{args.category}] {args.title} "
              f"(source: {args.source_target})")


def cmd_deliverable_retire():
    ap = argparse.ArgumentParser(prog="beacon deliverable retire", add_help=True)
    ap.add_argument("entry_id", help="retire する deliverable の id (dlv-N)")
    ap.add_argument("--reason", default="", help="なぜ廃止したか (任意)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(sys.argv[2:])

    data = load_project()
    try:
        entry = _dc.retire_deliverable(data, args.entry_id, reason=args.reason)
    except _dc.DeliverableValidationError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"type": "deliverable_retire",
                           "entry_id": args.entry_id, "reason": args.reason})
    _regenerate_map(data)
    if args.json:
        print(json.dumps(entry, ensure_ascii=False))
    else:
        print(f"✓ deliverable {args.entry_id} を retire (現在地マップから脱落)")


def cmd_deliverable_supersede():
    ap = argparse.ArgumentParser(prog="beacon deliverable supersede", add_help=True)
    ap.add_argument("old_id", help="置き換えられる先行 deliverable の id (dlv-N)")
    _entry_args(ap)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(sys.argv[2:])

    data = load_project()
    try:
        successor = _dc.supersede_deliverable(data, args.old_id, {
            "source": {"target_id": args.source_target, "kind": args.source_kind},
            "category": args.category,
            "title": args.title,
            "summary": args.summary,
            "ref": args.ref,
            "tags": _tags_with_area(args.tags, args.area),
        })
    except _dc.DeliverableValidationError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    save_project(data, op={"type": "deliverable_supersede",
                           "old_id": args.old_id, "new_id": successor["id"]})
    _regenerate_map(data)
    if args.json:
        print(json.dumps(successor, ensure_ascii=False))
    else:
        print(f"✓ deliverable {args.old_id} → {successor['id']} に supersede: "
              f"[{args.category}] {args.title}")


def cmd_deliverable_map():
    ap = argparse.ArgumentParser(prog="beacon deliverable map", add_help=True)
    ap.add_argument("--profession", default=None,
                    help="render する職種 (既定はプロジェクトの職種)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(sys.argv[2:])

    data = load_project()
    rendered = _dm.render_map(data, profession=args.profession)
    if args.json:
        summary = _dm.summarize_map(data)
        print(json.dumps({"summary": summary, "rendered": rendered},
                         ensure_ascii=False))
    else:
        print(rendered)
