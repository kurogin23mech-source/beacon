import os
import shutil
import subprocess
import textwrap

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_HTML = os.path.join(REPO, "server", "static", "index.html")

pytestmark = pytest.mark.skipif(shutil.which("node") is None,
                                reason="node not installed")


def _extract_fns() -> str:
    with open(INDEX_HTML, encoding="utf-8") as f:
        html = f.read()
    start = html.index("const DECIDED_BY_LABEL")
    end = html.index("function ensureDecisionsLoaded")
    block = html[start:end]
    assert "function renderDecisionLog" in block, "renderDecisionLog not found"
    assert "function renderDecisionEvent" in block, "renderDecisionEvent not found"
    return block


HARNESS = textwrap.dedent(r"""
    function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}

    __RENDER_BLOCK__

    const A = (c,m) => { if(!c){ console.error("FAIL: "+m); process.exit(1); } };

    const one = [{ decision_id: "d-1", kind: "completion_approval",
                   decision: "ms を observing にする", rationale: "AC 達成",
                   decided_by: "autonomous-AI", created_at: "2026-08-29T00:00:00Z",
                   related: { target_id: "ms-9" } }];

    // --- c. populated panel heading is "decision", not 決定ログ --------------
    let h = renderDecisionLog(one);
    A(h.includes("dec-log-label"), "panel label rendered");
    A(/decision\b/.test(h), "heading reads 'decision' (matches English sub-tab)");
    A(!h.includes("決定ログ"), "heading must not regress to 決定ログ (language split)");
    A(h.includes("ms を observing にする"), "event body rendered");
    A(h.includes(">1<") || h.includes("dec-count"), "count badge present");

    // --- loaded + empty → '' (produced-but-invisible stays quiet) ----------
    A(renderDecisionLog([]) === "", "loaded-empty → '' (no panel)");
    A(renderDecisionLog(null) === "", "null (no opts) → ''");
    A(renderDecisionLog([], {}) === "", "loaded-empty with opts → ''");
    A(renderDecisionLog([], { loading: false }) === "",
      "explicit not-loading + empty → ''");

    // --- b. loading + empty → placeholder, NOT '' and NOT empty-state ------
    h = renderDecisionLog([], { loading: true });
    A(h !== "", "loading + empty must render a placeholder, not ''");
    A(h.includes("dec-log-loading"), "placeholder uses dec-log-loading");
    A(h.includes("読み込み中"), "placeholder says loading");
    A(!h.includes("dec-log-label"), "loading placeholder is not the populated label");

    // --- b. loading is ignored once decisions actually exist ---------------
    h = renderDecisionLog(one, { loading: true });
    A(!h.includes("dec-log-loading"), "real decisions win over the loading flag");
    A(h.includes("ms を observing にする"), "real content shown even if loading flag set");

    console.log("ALL_PASS");
""")


def test_decision_log_render(tmp_path):
    script = HARNESS.replace("__RENDER_BLOCK__", _extract_fns())
    p = tmp_path / "decision_log_test.mjs"
    p.write_text(script, encoding="utf-8")
    result = subprocess.run(["node", str(p)], capture_output=True, text=True)
    assert result.returncode == 0, f"node render test failed:\n{result.stderr}\n{result.stdout}"
    assert "ALL_PASS" in result.stdout


def test_decision_loading_wired_at_every_callsite():
    with open(INDEX_HTML, encoding="utf-8") as f:
        html = f.read()
    assert "function isDecisionsPending()" in html, \
        "the shared 'is the decision stream pending?' getter must exist"
    assert "return state.decisions === null;" in html, \
        "isDecisionsPending must be the one place that reads the null sentinel"
    assert "const decLoading = isDecisionsPending();" in html, \
        "MS card must derive decLoading from the shared getter, not an inline sentinel"
    assert "const decCount = decLoading ? '…' : decisions.length;" in html, \
        "decision tab count must show … while loading, not 0"
    assert "tab('decision', 'decision', decCount)" in html, \
        "decision tab must render the loading-aware count"
    assert "renderDecisionLog(decisions, { loading: decLoading })" in html, \
        "decision tab content must pass the loading flag through"
    modal_calls = html.count(
        "renderDecisionLog(decisionsForTarget(state.decisions, "
    )
    assert modal_calls >= 2, \
        f"expected the 2 modal callsites, found {modal_calls}"
    assert html.count(
        "), { loading: isDecisionsPending() })"
    ) >= 2, "both opportunity & account modal decision logs must pass loading via the getter"
    assert "loading: state.decisions === null" not in html, \
        "no callsite may re-type the null sentinel inline; all go through the getter"


def test_root_header_has_no_progress_rollup():
    with open(INDEX_HTML, encoding="utf-8") as f:
        html = f.read()
    assert "const openTitle = openProvided" not in html, \
        "the approximate-open title logic (part of the removed rollup) must be gone"
    assert '<span class="root-hdr-count"${openTitle}>' not in html, \
        "the rollup count span must be gone from the header"
    assert 'class="root-hdr-rollup"' not in html, \
        "the progress rollup markup must be gone from the header"
