import importlib.util
import os

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _unknown_marker(bd):
    return bd.UNKNOWN_REASON_SENTINEL


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def bd():
    import bus_delivery
    return bus_delivery


@pytest.fixture(scope="module")
def claude_hook():
    return _load(os.path.join("bin", "beacon-bus-inbox-hook.py"), "_claude_hook")


@pytest.fixture(scope="module")
def codex_hook():
    return _load(os.path.join("scripts", "codex-inbox-hook.py"), "_codex_hook")


def _declared_reasons(bd) -> dict:
    found = {name: getattr(bd, name) for name in dir(bd)
             if name.startswith("DOWNGRADE_")
             and isinstance(getattr(bd, name), str)}
    found["_DOWNGRADE_ALLOWLIST_MISS"] = getattr(
        bd, "_DOWNGRADE_ALLOWLIST_MISS", "")
    return found


def test_the_reason_set_is_discovered_not_assumed(bd):
    reasons = _declared_reasons(bd)
    assert len(reasons) >= 3, reasons
    assert "DOWNGRADE_NON_SYSTEM_ENVELOPE" in reasons
    assert "DOWNGRADE_RETIRED_CHANNEL" in reasons
    assert "_DOWNGRADE_ALLOWLIST_MISS" in reasons


def test_every_declared_reason_has_advice_of_its_own(bd, claude_hook):
    missing = []
    for name, value in sorted(_declared_reasons(bd).items()):
        advice = claude_hook._downgrade_advice(value)
        if _unknown_marker(bd) in advice:
            missing.append(name)
    assert not missing, (
        "これらの降格理由に専用の案内がありません (未知タグの fallback に落ちて "
        f"います): {missing}。bus_delivery に理由を足したら "
        "_downgrade_advice にも分岐を足してください。"
    )


def test_no_two_declared_reasons_share_one_advice(bd, claude_hook):
    seen = {}
    for name, value in sorted(_declared_reasons(bd).items()):
        advice = claude_hook._downgrade_advice(value)
        if advice in seen:
            pytest.fail(f"{name} と {seen[advice]} の案内が同一です: {advice!r}")
        seen[advice] = name


def test_the_advice_never_blames_the_allowlist_when_the_channel_is_on_it(
        bd, claude_hook):
    on_allowlist = [v for k, v in _declared_reasons(bd).items()
                    if k != "_DOWNGRADE_ALLOWLIST_MISS" and v]
    assert on_allowlist, "allowlist 済で起きる理由が 1 つも見つかりません"
    for value in on_allowlist:
        advice = claude_hook._downgrade_advice(value)
        assert "not in bus_auto_execute_channels" not in advice, \
            f"{value!r}: channel は許可リストに在るのに、許可リスト漏れと案内しています"
        assert "auto-execute add" not in advice, \
            f"{value!r}: 許可を足す方向 (= 真因と逆) に誘導しています"


def test_every_declared_reason_lands_in_its_own_counter(bd, codex_hook):
    tally_fn = codex_hook.tally_downgrade_reasons

    folded = []
    for name, value in sorted(_declared_reasons(bd).items()):
        counts = tally_fn([(value, "")], bd=bd)
        if counts.get("other"):
            folded.append(name)
    assert not folded, (
        f"これらの理由が 'other' に畳まれています: {folded} — "
        "digest に専用の件数と案内が出ません。"
    )
