from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import bus_liveness

_SRC = os.path.join(os.path.dirname(__file__), "..", "lib", "cmd_bus.py")


def _renderer_source() -> str:
    return open(_SRC, encoding="utf-8").read()


def test_the_picker_row_carries_the_wedged_marker():
    src = _renderer_source()
    assert "reach_tag" in src, (
        "候補一覧の行に reachable の印が配線されていません — 詰まっている相手が "
        "healthy の顔で並びます (ms-166 e-6778)")
    printed = [ln for ln in src.splitlines()
               if "print(" in ln or "f\"" in ln]
    assert any("{reach_tag}" in ln for ln in printed), (
        "reach_tag を組み立てているが行の出力に入れていません")


def test_the_marker_fires_only_on_a_definitive_wedge():
    src = _renderer_source()
    assert 's.get("reachable") is False' in src, (
        "reachable の真偽を `is False` で判定していません — truthy 判定だと None "
        "(= 不明) まで詰まり扱いになり、idle な相手が警告だらけになります:\n"
        "契約は bus_liveness.is_reachable を参照")
    assert bus_liveness.is_reachable(True, None) is True, "None は live 扱いのはず"
    assert bus_liveness.is_reachable(True, False) is False, "確定的な詰まりは false"
    assert bus_liveness.is_reachable(False, None) is False, "live でなければ false"


def test_the_filter_still_does_not_silently_drop_wedged_candidates():
    src = _renderer_source()
    i = src.index("healthy_only = os.environ.get")
    window = src[i:i + 1200]
    assert "reachable" not in window, (
        "--healthy の filter に reachable を織り込んでいます。候補から黙って落とすと "
        "「なぜ出てこないのか」が分からず、無言で落とす害に戻ります。"
        "見せて選ばせる形を維持してください (ms-166 e-6778)")


def test_the_skill_tells_the_operator_about_the_marker():
    root = os.path.join(os.path.dirname(__file__), "..")
    copies = ["skills/beacon-dm-send.md",
              "shared/skills/beacon-dm-send/SKILL.md",
              "plugins/beacon/skills/beacon-dm-send/SKILL.md"]
    for rel in copies:
        path = os.path.join(root, rel)
        assert os.path.exists(path), "Skill のコピーが見つかりません: " + rel
        body = open(path, encoding="utf-8").read()
        assert "詰まり" in body, (
            rel + " に詰まりの印の説明がありません — 3 コピーは同期が要ります "
            "(正本は skills/<name>.md、配布は shared/ と plugins/)")
        assert "reachable" in body, rel + " に reachable の語がありません"
