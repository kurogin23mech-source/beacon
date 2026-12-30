from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


INIT_SKILL = REPO / "skills" / "beacon-init.md"
ONBOARD_SKILL = REPO / "skills" / "beacon-onboard.md"
JOIN_HTML = REPO / "server" / "static" / "join.html"


def _assert_has_all(text: str, markers: list[str], where: str) -> None:
    missing = [m for m in markers if m not in text]
    assert not missing, (
        f"{where}: missing required hallucination-guard markers: {missing!r}. "
        f"These markers are the structural pin for e-2370 (= prevent install "
        f"prompt from fabricating a GitHub owner). If you intentionally moved "
        f"the wording, update this test to track the new wording."
    )


def test_beacon_init_skill_has_owner_guard():
    assert INIT_SKILL.exists(), f"{INIT_SKILL} must exist"
    text = INIT_SKILL.read_text(encoding="utf-8")
    _assert_has_all(
        text,
        [
            "GitHub owner / repo の取り扱い",
            "e-2370",
            "gh repo view",
            "git remote get-url origin",
            "<your-github-owner>",
            "<your-repo-name>",
            "推測してはならない",
        ],
        where=str(INIT_SKILL.relative_to(REPO)),
    )


def test_beacon_onboard_skill_has_owner_guard():
    assert ONBOARD_SKILL.exists(), f"{ONBOARD_SKILL} must exist"
    text = ONBOARD_SKILL.read_text(encoding="utf-8")
    _assert_has_all(
        text,
        [
            "GitHub owner / repo の取り扱い",
            "e-2370",
            "gh repo view",
            "git remote get-url origin",
            "<your-github-owner>",
            "<your-repo-name>",
            "推測してはならない",
        ],
        where=str(ONBOARD_SKILL.relative_to(REPO)),
    )


def test_join_html_setup_prompt_has_owner_guard():
    assert JOIN_HTML.exists(), f"{JOIN_HTML} must exist"
    text = JOIN_HTML.read_text(encoding="utf-8")

    assert "function buildSetupPrompt" in text, (
        "server/static/join.html must still define buildSetupPrompt(). "
        "If it was renamed, update this test to track the new entry point."
    )

    _assert_has_all(
        text,
        [
            "e-2370",
            "gh repo view",
            "git remote get-url origin",
            "<your-github-owner>",
            "<your-repo-name>",
            "推測しない",
        ],
        where=str(JOIN_HTML.relative_to(REPO)),
    )


def test_install_surfaces_do_not_hardcode_sample_owner():
    for path in (INIT_SKILL, ONBOARD_SKILL, JOIN_HTML):
        text = path.read_text(encoding="utf-8")
        forbidden = [
            "acme-corp/",
            "foo-org/",
            "example-user/",
            "your-username/",
        ]
        for f in forbidden:
            assert f not in text, (
                f"{path.relative_to(REPO)} contains forbidden sample owner "
                f"{f!r}. Use the canonical placeholder <your-github-owner> "
                f"instead (= e-2370 structural rule)."
            )
