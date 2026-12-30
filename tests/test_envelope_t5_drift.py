from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BUS_ENVELOPE_MJS = REPO_ROOT / "channel" / "bus-envelope.mjs"

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import envelope as env_mod


def _have_node() -> bool:
    return shutil.which("node") is not None


pytestmark = pytest.mark.skipif(
    not _have_node(),
    reason="node not available — cross-language drift check needs Node",
)


def _read_js_constants() -> dict:
    script = textwrap.dedent(f"""
        import {{ T5_PING_KEYS, T5_PING_VALUE_MAX_LEN }} from '{BUS_ENVELOPE_MJS.as_posix()}'
        const out = {{
          ping_keys: [...T5_PING_KEYS].sort(),
          ping_value_max_len: T5_PING_VALUE_MAX_LEN,
        }}
        process.stdout.write(JSON.stringify(out))
    """)
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"node probe failed (rc={proc.returncode}): "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
        )
    return json.loads(proc.stdout)


def test_t5_ping_keys_match_between_python_and_js():
    js = _read_js_constants()
    py_keys = sorted(env_mod.T5_PING_KEYS)
    assert js["ping_keys"] == py_keys, (
        f"T5_PING_KEYS drift detected — "
        f"python={py_keys}, js={js['ping_keys']}. "
        f"Update both server/envelope.py and channel/bus-envelope.mjs."
    )


def test_t5_ping_value_max_len_matches_between_python_and_js():
    js = _read_js_constants()
    assert js["ping_value_max_len"] == env_mod.T5_PING_VALUE_MAX_LEN, (
        f"T5_PING_VALUE_MAX_LEN drift detected — "
        f"python={env_mod.T5_PING_VALUE_MAX_LEN}, "
        f"js={js['ping_value_max_len']}. "
        f"Update both server/envelope.py and channel/bus-envelope.mjs."
    )
