from __future__ import annotations

import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def _bash_notice(verb: str) -> str:
    text = (REPO / "bin" / "beacon").read_text(encoding="utf-8")
    arm = re.search(
        r"^    %s\)\n(.*?)^        ;;" % re.escape(verb),
        text, re.S | re.M)
    assert arm, f"no `{verb})` arm in bin/beacon"
    lines = []
    for raw in arm.group(1).splitlines():
        stripped = raw.strip()
        if not stripped.startswith("echo "):
            continue
        body = stripped[len("echo "):].strip()
        if body in ('""', "''"):
            lines.append("")
            continue
        assert body[0] == body[-1] and body[0] in "\"'", (
            f"unhandled echo form in `{verb})`: {raw!r}")
        lines.append(body[1:-1])
    assert lines, f"`{verb})` arm prints nothing"
    return "\n".join(lines)


def _python_notice(verb: str) -> str:
    from beacon_cli.dispatch import _REMOVED_VERBS
    assert verb in _REMOVED_VERBS, f"{verb} missing from _REMOVED_VERBS"
    return _REMOVED_VERBS[verb]


def test_trek_removal_notice_is_identical_on_both_frontends():
    bash = _bash_notice("trek")
    python = _python_notice("trek")
    assert bash == python, (
        "the two frontends print different removal notices.\n"
        "--- bin/beacon ---\n" + bash +
        "\n--- beacon_cli/dispatch.py ---\n" + python
    )


def test_the_parity_check_itself_fails_on_drift():
    bash = _bash_notice("trek")
    python = _python_notice("trek")
    assert bash and python, "both notices must be non-empty to compare at all"
    assert bash.replace("removed", "retired") != python, (
        "a changed word still compared equal — the comparison is not looking "
        "at the text")


def test_every_removed_verb_has_both_halves():
    from beacon_cli.dispatch import _REMOVED_VERBS
    for verb in _REMOVED_VERBS:
        assert _bash_notice(verb), f"{verb}: no bash arm for a removed verb"
