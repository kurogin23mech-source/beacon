from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

import bus_liveness


def test_js_state_terminated_matches_python():
    src = (REPO / "channel" / "bus-state-marker.mjs").read_text(encoding="utf-8")
    m = re.search(r"export const STATE_TERMINATED = '([^']*)'", src)
    assert m, "bus-state-marker.mjs lost its STATE_TERMINATED constant"
    js_value = m.group(1)
    assert js_value == bus_liveness.STATE_TERMINATED, (
        "bus-state-marker.mjs STATE_TERMINATED drifted from "
        "bus_liveness.STATE_TERMINATED — edit both together")


def test_bus_mjs_uses_the_shared_constant_not_a_bare_string():
    src = (REPO / "channel" / "bus.mjs").read_text(encoding="utf-8")
    import_line = next(
        (ln for ln in src.splitlines()
         if "from './bus-state-marker.mjs'" in ln), "")
    assert "STATE_TERMINATED" in import_line, (
        "bus.mjs no longer imports STATE_TERMINATED from bus-state-marker.mjs")
    assert "declaredState = STATE_TERMINATED" in src, (
        "bus.mjs shutdown path should assign STATE_TERMINATED, not a bare literal")
