from __future__ import annotations

import re
from typing import Optional


_SEGMENT_CHARS = r"[A-Za-z0-9_=.+\- ]"
_NON_LAST_SEGMENT_RE = re.compile(rf"^{_SEGMENT_CHARS}+$")
_LAST_SEGMENT_NOWILD_RE = re.compile(rf"^{_SEGMENT_CHARS}+$")
_LAST_SEGMENT_WILD_RE = re.compile(rf"^(\*|{_SEGMENT_CHARS}+\*?)$")

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*\n", re.DOTALL)


class ApprovedActionsError(ValueError):
    pass


def validate_action(
    action: str, *, allow_last_segment_wildcard: bool = False
) -> None:
    if not isinstance(action, str):
        raise ApprovedActionsError(f"action must be a string: {action!r}")
    if not action or action != action.strip():
        raise ApprovedActionsError(
            f"action must be non-empty with no leading/trailing whitespace: "
            f"{action!r}"
        )
    if any(c in action for c in "\n\r\t"):
        raise ApprovedActionsError(
            f"action must not contain control chars: {action!r}"
        )

    segments = action.split(":")
    if not all(segments):
        raise ApprovedActionsError(
            f"action has empty segment (double colon or leading/trailing ':'): "
            f"{action!r}"
        )

    *non_last, last = segments
    for seg in non_last:
        if "*" in seg or "?" in seg:
            raise ApprovedActionsError(
                f"wildcards allowed only in last segment: {action!r}"
            )
        if not _NON_LAST_SEGMENT_RE.match(seg):
            raise ApprovedActionsError(
                f"segment contains forbidden chars: {seg!r} in {action!r}"
            )

    last_re = (
        _LAST_SEGMENT_WILD_RE
        if allow_last_segment_wildcard
        else _LAST_SEGMENT_NOWILD_RE
    )
    if not last_re.match(last):
        if allow_last_segment_wildcard:
            raise ApprovedActionsError(
                f"last segment must be '*', '<chars>', or '<chars>*': "
                f"{last!r} in {action!r}"
            )
        raise ApprovedActionsError(
            f"wildcards forbidden for this tier (T1/T3/T5 require strict "
            f"enumeration): {action!r}"
        )


def validate_actions(
    actions: list[str], *, allow_last_segment_wildcard: bool = False
) -> None:
    if not isinstance(actions, list):
        raise ApprovedActionsError(
            f"actions must be a list: got {type(actions).__name__}"
        )
    for a in actions:
        validate_action(a, allow_last_segment_wildcard=allow_last_segment_wildcard)


def matches(authorized: list[str], requested: str) -> bool:
    if not isinstance(requested, str) or not requested:
        return False
    if "*" in requested or "?" in requested:
        return False
    req_segs = requested.split(":")
    if not all(req_segs):
        return False
    for pat in authorized:
        pat_segs = pat.split(":")
        if len(pat_segs) != len(req_segs):
            continue
        if any(p != r for p, r in zip(pat_segs[:-1], req_segs[:-1])):
            continue
        p_last, r_last = pat_segs[-1], req_segs[-1]
        if p_last == "*":
            return True
        if p_last.endswith("*"):
            if r_last.startswith(p_last[:-1]):
                return True
        elif p_last == r_last:
            return True
    return False


def parse_spec_frontmatter(content: str) -> Optional[list[str]]:
    if not isinstance(content, str):
        return None
    m = _FRONTMATTER_RE.match(content)
    if not m:
        return None
    lines = m.group(1).split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.startswith("approved_actions:"):
            i += 1
            continue
        after = line[len("approved_actions:"):].strip()
        if after:
            if after.startswith("[") and after.endswith("]"):
                inner = after[1:-1].strip()
                if not inner:
                    return []
                return [
                    s.strip().strip('"').strip("'")
                    for s in inner.split(",")
                    if s.strip()
                ]
            raise ApprovedActionsError(
                f"approved_actions inline value must be a YAML list "
                f"[a, b]: got {after!r}"
            )
        i += 1
        items: list[str] = []
        while i < len(lines):
            entry = lines[i]
            stripped = entry.strip()
            if not stripped:
                i += 1
                continue
            if stripped.startswith("- "):
                items.append(stripped[2:].strip().strip('"').strip("'"))
                i += 1
                continue
            break
        return items
    return None
