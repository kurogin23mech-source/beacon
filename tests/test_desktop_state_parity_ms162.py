import os
import re

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(REPO, "server", "static", "index.html")
LAYER = os.path.join(REPO, "desktop", "layer.js")


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _shared_region(web: str) -> str:
    m = re.search(r"// @BUILD:SHARED-START\n(.*?)// @BUILD:SHARED-END", web, re.DOTALL)
    assert m, "SHARED markers not found in server/static/index.html"
    return re.sub(r"// @BUILD:SKIP-START\n.*?// @BUILD:SKIP-END\n?", "",
                  m.group(1), flags=re.DOTALL)


def _strip_comments(js: str) -> str:
    return re.sub(r"//[^\n]*", "", js)


def _defines_state_slot(layer: str, slot: str) -> bool:
    js = _strip_comments(layer)
    lit = re.search(r"\blet state = \{(.*?)\n\};", js, re.DOTALL)
    body = lit.group(1) if lit else ""
    if re.search(r"(?<![.\w])" + re.escape(slot) + r"\s*:", body):
        return True
    return bool(re.search(r"\bstate\." + re.escape(slot) + r"\s*=", js))


def _defines_datasource_method(layer: str, name: str) -> bool:
    js = _strip_comments(layer)
    m = re.search(r"\bconst dataSource = \{(.*?)\n\};", js, re.DOTALL)
    body = m.group(1) if m else ""
    return bool(re.search(r"(?<![.\w])" + re.escape(name) + r"\s*:", body))


def test_shared_actually_dereferences_these():
    shared = _shared_region(_read(WEB))
    assert "state.targetTab[" in shared, "expected state.targetTab[...] index access in SHARED"
    assert "dataSource.loadDecisions(" in shared, "expected dataSource.loadDecisions() call in SHARED"
    assert "state.decisions" in shared, "expected state.decisions usage in SHARED"
    assert "dataSource.loadDeliverables(" in shared, "expected dataSource.loadDeliverables() call in SHARED"
    assert "state.deliverables" in shared, "expected state.deliverables usage in SHARED"


def test_layer_defines_targetTab():
    assert _defines_state_slot(_read(LAYER), "targetTab"), (
        "desktop/layer.js state must define `targetTab` — SHARED render does "
        "state.targetTab[ms.id] and undefined[ms.id] crashes the desktop app "
        "when a milestone card is expanded."
    )


def test_layer_defines_decisions_slots():
    layer = _read(LAYER)
    assert _defines_state_slot(layer, "decisions"), (
        "desktop/layer.js state must define `decisions` (decision-log cache)."
    )
    assert _defines_state_slot(layer, "decisionsLoading"), (
        "desktop/layer.js state must define `decisionsLoading`."
    )


def test_layer_defines_loadDecisions():
    assert _defines_datasource_method(_read(LAYER), "loadDecisions"), (
        "desktop/layer.js dataSource must define `loadDecisions` — SHARED calls "
        "dataSource.loadDecisions() and calling undefined crashes the desktop app."
    )


def test_layer_defines_deliverables_slots():
    layer = _read(LAYER)
    assert _defines_state_slot(layer, "deliverables"), (
        "desktop/layer.js state must define `deliverables` (produced-value cache) "
        "— SHARED renderDeliverables(state.deliverables, ...) reads it (ms-162 e-5837)."
    )
    assert _defines_state_slot(layer, "deliverablesLoading"), (
        "desktop/layer.js state must define `deliverablesLoading`."
    )


def test_layer_defines_loadDeliverables():
    assert _defines_datasource_method(_read(LAYER), "loadDeliverables"), (
        "desktop/layer.js dataSource must define `loadDeliverables` — SHARED calls "
        "dataSource.loadDeliverables() and calling undefined crashes the desktop app."
    )


def test_layer_extracts_arrays_from_endpoint_objects():
    layer = _strip_comments(_read(LAYER))
    assert "r.decisions" in layer, (
        "loadDecisions must extract r.decisions from the endpoint object, "
        "not assign the whole {decisions,count} object to state.decisions."
    )
    assert "r.deliverables" in layer, (
        "loadDeliverables must extract r.deliverables from the endpoint object, "
        "not assign the whole {deliverables,...} object to state.deliverables."
    )
