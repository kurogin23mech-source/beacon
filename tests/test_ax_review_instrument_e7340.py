import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import review_spine

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(REPO, "skills", "ax-review")


def _origin():
    with open(os.path.join(BASE, "principles.md"), encoding="utf-8") as fh:
        return fh.read()


def _harness():
    with open(os.path.join(BASE, "SKILL.md"), encoding="utf-8") as fh:
        return fh.read()


PRINCIPLE_HEADINGS = (
    "### P1 操作の語彙を閉じる",
    "### P2 作れるものは読める",
    "### P3 危険な操作は、禁止ではなく経路ごと封じる",
    "### P4 同じ操作を 2 回呼んでも壊れない",
    "### P5 見て回れ、辿れる",
    "### P6 失敗は、種類つきの文字で返す",
    "### P7 文脈は役ごとに絞る",
    "### P8 記録は追記だけ",
)


def test_origin_declares_all_eight_principles():
    src = _origin()
    missing = [h for h in PRINCIPLE_HEADINGS if h not in src]
    assert not missing, (
        "原典から原則が消えています: %s。原則を増減するなら、この一覧も同時に直す "
        "(両方を直させることが、片方だけ消える事故を防ぐ唯一の仕掛け)" % missing)


def test_origin_declares_the_two_cross_cutting_lenses_with_their_tokens():
    src = _origin()
    for jp, token in (("命名の一貫性", "naming"), ("最小驚き", "least-surprise")):
        assert jp in src, jp
        assert "`%s`" % token in src, (
            "原典が横断レンズ %r の報告トークン %r を名乗っていません。"
            "原典だけ読んだ judge が綴りを導けません" % (jp, token))


def _first_column_of_table_under(heading):
    src = _origin()
    i = src.index(heading)
    nxt = src.find("\n## ", i + 1)
    section = src[i:nxt if nxt != -1 else len(src)]
    rows = [ln for ln in section.splitlines() if ln.startswith("|")]
    out = set()
    for ln in rows[2:]:
        cell = ln.split("|")[1].strip()
        cell = re.sub(r"^\*\*|\*\*$", "", cell).strip()
        if cell:
            out.add(cell)
    return out


def test_origin_declares_the_four_failure_classes():
    got = _first_column_of_table_under("## 4. 失敗の分類")
    assert got == {"届いていない", "指せない", "言えない", "確かめられない"}, (
        "失敗の分類が原典の定義表と食い違っています: %s。分類を増減するなら harness の "
        "failure_class の値域も同時に直す" % sorted(got))


def test_origin_declares_the_three_weights():
    got = _first_column_of_table_under("## 5. 重さの付け方")
    assert got == {"顧客に届く", "手が失われる・二重になる", "人の手間が増える"}, (
        "重さの語彙が原典の定義表と食い違っています: %s。増減するなら harness の "
        "severity の値域も同時に直す" % sorted(got))


REQUIRED_FINDING_KEYS = (
    "principle", "surface", "defect", "failure_class",
    "what_goes_wrong", "structural_fix", "severity", "detectability",
)


def test_harness_requires_every_finding_key():
    src = _harness()
    missing = [k for k in REQUIRED_FINDING_KEYS if '"%s"' % k not in src]
    assert not missing, (
        "harness の出力スキーマから必須キーが消えています: %s。欄を増減するなら、"
        "この一覧も同時に直す" % missing)


def test_harness_requires_the_per_principle_verdict_map():
    src = _harness()
    assert "principles_reviewed" in src
    for v in ("ok", "finding", "unchecked"):
        assert '"%s"' % v in src or "`%s`" % v in src, v
    assert "basis" in src, (
        "principles_reviewed の裏付け欄 (basis) が消えています。裸の値だけに戻すと、"
        "10 キー全部を無検証で ok と書いた出力と区別できません")


def test_harness_names_every_principle_the_origin_declares():
    src = _harness()
    missing = [n for n in range(1, 9) if "P%d" % n not in src]
    assert not missing, "harness が名指ししていない原則: %s" % missing


def test_the_weight_key_is_the_one_the_fold_reads():
    folded = review_spine.aggregate_review_reports([
        {"review_type": "ax", "findings": [
            {"title": "t", "file": "f", "line": 1,
             "severity": "顧客に届く", "detectability": "silent"}]},
    ])
    got = folded["findings"][0]["severity"]
    assert got == "顧客に届く", (
        "fold が AX の重さを拾えていません (got=%r)。harness の重さのキー名と "
        "aggregate_review_reports が読むキー名が割れています" % got)
    assert '"severity"' in _harness(), (
        "harness が severity を宣言していません。fold はこのキーを読むので、"
        "別名にすると AX の指摘だけ重さが空になります")
