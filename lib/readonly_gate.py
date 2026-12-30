from __future__ import annotations

import os
from typing import Optional, Tuple

REASON_HELP = "help"
REASON_SURFACE_PROBE = "surface_probe"

REASON_ENV = {
    REASON_HELP: "BEACON_HELP_ONLY",
    REASON_SURFACE_PROBE: "BEACON_SURFACE_PROBE",
}

ALL_REASON_ENV_VARS = frozenset(REASON_ENV.values())

_REASON_ENV = REASON_ENV

PROBE_REFUSAL_EXIT = 97


def active_reason(env=None) -> Optional[str]:
    e = os.environ if env is None else env
    for reason in (REASON_HELP, REASON_SURFACE_PROBE):
        if e.get(REASON_ENV[reason]) == "1":
            return reason
    return None


def verb_is_read_only(verb_key: str) -> bool:
    try:
        from verb_ledger import classify
        entry = classify(verb_key)
    except Exception:
        return False
    return bool(entry) and entry.get("cls") == "Q"


def refusal(verb_key: str, reason: str, help_query: str = "") -> Tuple[str, bool, int]:
    if reason == REASON_SURFACE_PROBE:
        path = (help_query or verb_key.replace("_", " ")).strip()
        return (
            "beacon {0} — refused: the AX surface probe may only run read-only "
            "commands, and this verb is not one (ledger class != Q).\n"
            "This is the probe working as intended: the command's real behaviour "
            "would have written to the project.".format(path),
            True,
            PROBE_REFUSAL_EXIT,
        )
    path = (help_query or verb_key.replace("_", " ")).strip()
    return (
        "beacon {0} — no help entry is registered for this command, and it is "
        "not read-only, so it was NOT executed.\n"
        "Run 'beacon help' for the command list, or re-run without --help to "
        "actually perform it.".format(path),
        False,
        0,
    )
