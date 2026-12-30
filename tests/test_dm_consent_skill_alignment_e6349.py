from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import dm_consent

SKILL_COPIES = (
    ROOT / "skills" / "beacon-dm-send.md",
    ROOT / "shared" / "skills" / "beacon-dm-send" / "SKILL.md",
    ROOT / "plugins" / "beacon" / "skills" / "beacon-dm-send" / "SKILL.md",
)


def _load_guard():
    spec = importlib.util.spec_from_file_location(
        "_dm_consent_alignment_e6349",
        ROOT / "scripts" / "check-dm-consent-alignment.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_standalone_guard_is_green_on_this_tree():
    assert _load_guard().find_problems() == []


def test_the_standalone_guard_needs_no_pytest():
    src = (ROOT / "scripts" / "check-dm-consent-alignment.py").read_text()
    assert "import pytest" not in src
    assert "pytest" not in src.split('"""', 2)[2] or "python3 -m pytest" not in src


def test_ci_guards_script_does_not_invoke_pytest():
    lines = (ROOT / "scripts" / "ci-strict-drift-guards.sh").read_text().splitlines()
    offenders = [l for l in lines
                 if "pytest" in l and not l.lstrip().startswith("#")]
    assert not offenders, f"pytest を起動している行: {offenders}"


def _consent(**kw):
    base = dict(sender_user_id="", recipient_user_id="", channel="dm",
                is_reply=False, operation_envelope=False)
    base.update(kw)
    return dm_consent.classify_send_consent(**base)


def test_the_rule_does_not_look_at_the_project():
    import inspect
    params = set(inspect.signature(dm_consent.classify_send_consent).parameters)
    assert not {p for p in params if "project" in p.lower()}, params


def test_same_project_different_user_still_needs_confirmation():
    required, reason = _consent(sender_user_id="me@example.com",
                                recipient_user_id="colleague@example.com")
    assert required is True
    assert reason == dm_consent.CONSENT_REQUIRED_CROSS_USER


def test_same_user_is_the_only_identity_based_skip():
    required, reason = _consent(sender_user_id="me@example.com",
                                recipient_user_id="me@example.com")
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_SAME_USER


@pytest.mark.parametrize("kw,expected_reason", [
    ({"is_reply": True}, dm_consent.CONSENT_SKIP_REPLY),
    ({"channel": "claim-signal"}, dm_consent.CONSENT_SKIP_NON_DM),
    ({"operation_envelope": True}, dm_consent.CONSENT_SKIP_OPERATION),
])
def test_carve_outs_hold_for_a_cross_user_pair(kw, expected_reason):
    required, reason = _consent(sender_user_id="me@example.com",
                                recipient_user_id="colleague@example.com", **kw)
    assert required is False
    assert reason == expected_reason


def test_every_reason_constant_has_a_one_line_explanation():
    constants = {v for k, v in vars(dm_consent).items()
                 if k.startswith("CONSENT_SKIP_") or k.startswith("CONSENT_REQUIRED_")}
    missing = constants - set(dm_consent.CONSENT_REASON_EXPLANATIONS)
    assert not missing, f"説明が未登録の理由: {sorted(missing)}"
    stale = set(dm_consent.CONSENT_REASON_EXPLANATIONS) - constants
    assert not stale, f"対応する定数が無い説明: {sorted(stale)}"


def test_retired_reasons_live_in_their_own_map_not_the_live_one():
    live = set(dm_consent.CONSENT_REASON_EXPLANATIONS)
    retired = set(dm_consent.RETIRED_CONSENT_REASON_EXPLANATIONS)
    assert not (live & retired), f"両方に在る判定理由: {sorted(live & retired)}"
    constants = {v for k, v in vars(dm_consent).items()
                 if k.startswith("CONSENT_SKIP_") or k.startswith("CONSENT_REQUIRED_")}
    assert not (retired & constants), "引退させた理由が定数として生きている"
    for reason in retired:
        assert "未登録" not in dm_consent.explain_consent_reason(reason)


def test_unknown_reason_explains_itself_instead_of_raising():
    out = dm_consent.explain_consent_reason("some_new_reason")
    assert "some_new_reason" in out
    assert "dm_consent" in out


@pytest.mark.parametrize("path", SKILL_COPIES, ids=lambda p: p.parts[-2])
def test_skill_asks_the_cli_instead_of_restating_the_rule(path):
    text = path.read_text()
    assert "beacon bus consent-check" in text, "判定を CLI に問い合わせていない"
    assert "recipient_confirmation_required" in text, "返り field を説明していない"


@pytest.mark.parametrize("path", SKILL_COPIES, ids=lambda p: p.parts[-2])
def test_skill_no_longer_keys_the_decision_on_the_project(path):
    text = path.read_text()
    forbidden = [
        "same-project (同一プロジェクト) | 付けない",
        "| same-project | 付けない",
        "同一プロジェクトなら宛先確認は不要",
        "同じプロジェクトなら宛先確認は不要",
    ]
    hit = [f for f in forbidden if f in text]
    assert not hit, f"project 軸の判定が残っている: {hit}"


@pytest.mark.parametrize("path", SKILL_COPIES, ids=lambda p: p.parts[-2])
def test_skill_states_the_axis_explicitly(path):
    text = path.read_text()
    assert "別のユーザー" in text or "別ユーザー" in text
    assert "プロジェクトが同じかどうかではない" in text or \
           "プロジェクトが同じかは関係しない" in text or \
           "プロジェクトが同じかどうかは判定に関係ありません" in text


def test_the_three_skill_copies_agree_on_this_section():
    sections = []
    for p in SKILL_COPIES:
        t = p.read_text()
        sections.append(t[t.index("### Step 3.1:"):t.index("### Step 3.2:")])
    assert sections[0] == sections[1] == sections[2]


def _carve_outs():
    import cmd_bus
    return cmd_bus._CONSENT_CARVE_OUTS_NOT_CHECKED


def test_retired_consent_axes_are_not_offered_as_carve_outs():
    retired = set(dm_consent.RETIRED_CONSENT_REASON_EXPLANATIONS)
    assert retired, "前提: 引退した判定理由の辞書が空ではない"
    offered = {key for key, _label in _carve_outs()}
    leaked = offered & retired
    assert not leaked, (
        f"引退した判定理由が免除の案内に残っている: {sorted(leaked)}。"
        "その軸を真にする機構はもう無いので、案内は満たせない免除になる")


def test_the_two_outputs_of_consent_check_share_one_source():
    import inspect

    import cmd_bus
    src = inspect.getsource(cmd_bus.cmd_bus_consent_check)
    assert "_CONSENT_CARVE_OUTS_NOT_CHECKED" in src, (
        "免除の一覧が定数を経由していない — 手書きに戻った疑い")
    assert src.count("_CONSENT_CARVE_OUTS_NOT_CHECKED") >= 2, (
        "JSON と人間向け文面の片方しか定数を見ていない "
        "(= もう片方が手書きのまま古くなる構造が残っている)")
    assert "Trek 参加中" not in src, (
        "引退した免除 (Trek 参加) の案内が文面に直書きで戻っている")
