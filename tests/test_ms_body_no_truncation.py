from __future__ import annotations

import pathlib
import re

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB_INDEX = REPO_ROOT / "server" / "static" / "index.html"


def _read(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


class TestMsBodyNoMaxHeightClamp:
    def setup_method(self, _method):
        self.src = _read(WEB_INDEX)

    def test_no_finite_max_height_on_expanded_body(self):
        m = re.search(
            r"\.ms-card\.expanded\s+\.ms-body\s*\{([^}]*)\}",
            self.src,
        )
        assert m is not None, (
            "`.ms-card.expanded .ms-body` CSS rule disappeared — "
            "renderMilestoneCard relies on it to reveal the body."
        )
        block = m.group(1)
        forbidden = re.search(
            r"max-height\s*:\s*\d+(?:px|em|rem|vh)\s*;",
            block,
        )
        assert forbidden is None, (
            "ms-43 / e-2304 regression: `.ms-card.expanded .ms-body` has "
            f"a finite max-height clamp: `{forbidden.group(0)}`. This will "
            "silently clip MS cards with many entries (ms-43 hit 160+ "
            "entries and exceeded the old 8000px cap). Use "
            "`max-height: none` so all entries are reachable; rely on the "
            "outer page scroll for navigation."
        )
        assert re.search(r"max-height\s*:\s*none\s*;", block), (
            "`.ms-card.expanded .ms-body` should set `max-height: none` "
            "to let the body grow naturally."
        )

    def test_no_overflow_hidden_on_expanded_body(self):
        m = re.search(
            r"\.ms-card\.expanded\s+\.ms-body\s*\{([^}]*)\}",
            self.src,
        )
        assert m is not None
        block = m.group(1)
        assert not re.search(r"overflow\s*:\s*hidden\s*;", block), (
            "Expanded MS body has `overflow: hidden`; this clips child "
            "entries below the visible area. Use `overflow: visible`."
        )


class TestMsEntriesRenderedWithoutSlice:
    def setup_method(self, _method):
        self.src = _read(WEB_INDEX)

    def test_render_milestone_card_uses_full_entries_map(self):
        start = self.src.find("function renderMilestoneCard(")
        assert start != -1, "renderMilestoneCard function missing"
        body = self.src[start : start + 4000]
        bad = re.search(r"[Ee]ntries\.slice\s*\(\s*0\s*,\s*\d+\s*\)", body)
        assert bad is None, (
            "renderMilestoneCard truncates entries with "
            f"`{bad.group(0)}` — this is the failure mode e-2304 fixed. "
            "Render every entry; rely on outer page scroll."
        )
        assert "wiEntries.map(renderEntry)" in body, (
            "renderMilestoneCard no longer maps the full work-item entries; "
            "large MS cards will silently lose work-item rows."
        )
        assert "evEntries.map(renderEntry)" in body, (
            "renderMilestoneCard no longer maps the full evidence entries; "
            "large MS cards will silently lose evidence rows."
        )


class TestMsBodyTruncationFixIsDocumented:
    def setup_method(self, _method):
        self.src = _read(WEB_INDEX)
