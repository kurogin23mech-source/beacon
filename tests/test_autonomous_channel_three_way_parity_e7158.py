from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import textwrap

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

AUTONOMOUS_MJS = REPO / "channel" / "bus-autonomous-content.mjs"
QUALGATE_MJS = REPO / "channel" / "bus-qualgate.mjs"


def _js_via_node() -> dict | None:
    if shutil.which("node") is None:
        return None
    script = textwrap.dedent(f"""
        const a = await import({json.dumps(AUTONOMOUS_MJS.as_uri())})
        const q = await import({json.dumps(QUALGATE_MJS.as_uri())})
        process.stdout.write(JSON.stringify({{
          channel_to_skill: Object.keys(a.CHANNEL_TO_SKILL).sort(),
          pre_approved: [...q.PRE_APPROVED_CHANNELS].sort(),
        }}))
    """)
    proc = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        return None
    return json.loads(proc.stdout)


def _js_via_source() -> dict:
    a = AUTONOMOUS_MJS.read_text(encoding="utf-8")
    q = QUALGATE_MJS.read_text(encoding="utf-8")

    m = re.search(r"export const CHANNEL_TO_SKILL\s*=\s*Object\.freeze\(\{(.*?)\}\)",
                  a, re.DOTALL)
    assert m, "CHANNEL_TO_SKILL の宣言が見つからない (改名/削除された?)"
    skill_keys = sorted(re.findall(r"'([^']+)'\s*:", m.group(1)))

    m = re.search(r"export const PRE_APPROVED_CHANNELS\s*=\s*new Set\(\[(.*?)\]\)",
                  q, re.DOTALL)
    assert m, "PRE_APPROVED_CHANNELS の宣言が見つからない (改名/削除された?)"
    pre_keys = sorted(re.findall(r"'([^']+)'", m.group(1)))

    return {"channel_to_skill": skill_keys, "pre_approved": pre_keys}


def _js_enums() -> dict:
    return _js_via_node() or _js_via_source()


def test_every_gated_channel_has_a_dispatch_target():
    import bus_delivery as bd
    js = _js_enums()
    missing = sorted(set(bd.GATED_PROVENANCE_CHANNELS) - set(js["channel_to_skill"]))
    assert not missing, (
        f"証拠を要求する channel に振り分け先が無い: {missing}。"
        f"channel/bus-autonomous-content.mjs の CHANNEL_TO_SKILL に"
        f"起動する Skill を足すこと (当て先の無い自律指示は、指示が無いより悪い)"
    )


def test_no_dispatch_target_without_a_gate():
    import bus_delivery as bd
    js = _js_enums()
    orphan = sorted(set(js["channel_to_skill"])
                    - set(bd.GATED_PROVENANCE_CHANNELS)
                    - set(bd.RETIRED_PROVENANCE_CHANNELS))
    assert not orphan, (
        f"ゲートも引退登録も無い channel に振り分け先が在る: {orphan}。"
        f"証拠を要求しないまま自律起動できる経路になっている"
    )


def test_pre_approved_lists_agree_across_the_two_languages():
    import dm_qualgate as dq
    js = _js_enums()
    assert js["pre_approved"] == sorted(dq.PRE_APPROVED_CHANNELS), (
        f"事前承認一覧がズレている: JS={js['pre_approved']} / "
        f"Python={sorted(dq.PRE_APPROVED_CHANNELS)}。"
        f"channel/bus-qualgate.mjs と lib/dm_qualgate.py は lockstep"
    )


def test_the_three_places_name_the_same_channels():
    import bus_delivery as bd
    import dm_qualgate as dq
    js = _js_enums()
    gated = set(bd.GATED_PROVENANCE_CHANNELS)
    assert set(js["channel_to_skill"]) == gated, (
        f"振り分け先 {sorted(js['channel_to_skill'])} と "
        f"ゲート集合 {sorted(gated)} が一致しない")
    assert set(js["pre_approved"]) == gated, (
        f"事前承認 {sorted(js['pre_approved'])} と "
        f"ゲート集合 {sorted(gated)} が一致しない")
    assert set(dq.PRE_APPROVED_CHANNELS) == gated, (
        f"Python 側の事前承認 {sorted(dq.PRE_APPROVED_CHANNELS)} と "
        f"ゲート集合 {sorted(gated)} が一致しない")


def test_both_extraction_paths_agree_when_node_is_available():
    via_node = _js_via_node()
    if via_node is None:
        return
    assert via_node == _js_via_source(), (
        "node 経由とソース抽出の結果が違う — fallback の抽出規則が実態と"
        "ズレている (node 不在の CI で嘘の緑を出す)")
