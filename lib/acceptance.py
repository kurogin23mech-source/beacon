import re
from typing import Dict, List, Optional, Tuple

VERDICTS = ("met", "partial", "not-met")

NO_CRITERIA = "no-criteria"

WAIVED = "waived"

_NUMBERED_LINE = re.compile(r"^\s*(\d+)\s*[.)、]\s*(.+)$")
_BULLET_LINE = re.compile(r"^\s*[-*・]\s+(.+)$")
_INLINE_NUMBER = re.compile(r"\(?(\d+)\)\s*")

_ANY_NUMBER_MARKER = re.compile(r"(?:^|[\s(])(\d+)[.)]\s")


def _normalize(clause: str) -> str:
    return re.sub(r"\s+", " ", clause).strip()


def _collect_prefixed_lines(text: str, pattern) -> List[str]:
    found: List[str] = []
    for line in text.splitlines():
        m = pattern.match(line)
        if m:
            found.append(m.group(m.lastindex).strip())
        elif found and line.strip():
            found[-1] = found[-1] + " " + line.strip()
    return found


def _split_inline_numbers(text: str) -> List[str]:
    marks = list(_INLINE_NUMBER.finditer(text))
    if len(marks) < 2:
        return []
    if marks[0].start() > 8:
        return []
    numbers = [int(m.group(1)) for m in marks]
    if numbers != list(range(1, len(numbers) + 1)):
        return []
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        piece = text[m.end():end].strip()
        if piece:
            out.append(piece)
    return out


def _split_outside_parens(text: str, sep: str) -> List[str]:
    opens, closes = "([（「『【", ")]）」』】"
    out, buf, depth, i = [], [], 0, 0
    while i < len(text):
        ch = text[i]
        if ch in opens:
            depth += 1
        elif ch in closes:
            depth = max(0, depth - 1)
        if depth == 0 and text.startswith(sep, i):
            out.append("".join(buf).strip())
            buf = []
            i += len(sep)
            continue
        buf.append(ch)
        i += 1
    out.append("".join(buf).strip())
    return [p for p in out if p]


CONFIDENT = "confident"
UNCERTAIN = "uncertain"


def split_clauses_with_confidence(text: str) -> Tuple[List[str], str]:
    text = (text or "").strip()
    if not text:
        return [], CONFIDENT

    for pattern in (_BULLET_LINE, _NUMBERED_LINE):
        found = _collect_prefixed_lines(text, pattern)
        if len(found) >= 2:
            return [_normalize(c) for c in found], CONFIDENT

    inline = _split_inline_numbers(text)
    if len(inline) >= 2:
        return [_normalize(c) for c in inline], CONFIDENT

    numbered_looking = len(_ANY_NUMBER_MARKER.findall(text)) >= 2
    if numbered_looking:
        return [_normalize(text)], UNCERTAIN

    slashed = _split_outside_parens(text, " / ")
    if len(slashed) >= 2:
        return [_normalize(c) for c in slashed], CONFIDENT

    return [_normalize(text)], CONFIDENT


def split_clauses(text: str) -> List[str]:
    clauses, _confidence = split_clauses_with_confidence(text)
    return clauses


def clause_count(text: str) -> int:
    return len(split_clauses(text))


def parse_verdict_arg(raw: str, total: int) -> Tuple[int, str, str]:
    raw = (raw or "").strip()
    if not raw:
        raise ValueError(
            "受入条件の判定が空です。形は --ac \"<節番号>:<met|partial|not-met>[:<根拠>]\" "
            "(例: --ac \"1:met:commit abc1234 の lib/foo.py で満たした\")")
    bits = raw.split(":", 2)
    if len(bits) < 2:
        raise ValueError(
            f"受入条件の判定 '{raw}' が解けません。形は "
            f"\"<節番号>:<met|partial|not-met>[:<根拠>]\" です "
            f"(節番号は 1 から {total})")
    index_raw, verdict = bits[0].strip(), bits[1].strip()
    evidence = bits[2].strip() if len(bits) > 2 else ""
    if not index_raw.isdigit():
        raise ValueError(
            f"節番号 '{index_raw}' が数字ではありません。1 から {total} の番号で "
            f"どの節への判定かを指してください")
    index = int(index_raw)
    if not 1 <= index <= total:
        raise ValueError(
            f"節番号 {index} は範囲外です (この受入条件は {total} 節)。"
            f"節の数が合わないなら、受入条件の文面を読み直してください")
    if verdict not in VERDICTS:
        raise ValueError(
            f"判定 '{verdict}' は未知です。{' / '.join(VERDICTS)} のいずれかを "
            f"使ってください (partial = 一部達成、not-met = 未達。"
            f"未達でも記録に残せば done にできます — 隠さないことが目的です)")
    return index, verdict, evidence


def build_adjudication(criteria: str, raw_verdicts: List[str]) -> Dict:
    clauses, confidence = split_clauses_with_confidence(criteria)
    total = len(clauses)
    if total == 0:
        raise ValueError(
            "受入条件が空のタスクに節ごとの判定は出せません "
            f"(この場合は {NO_CRITERIA} として記録されます)")

    seen: Dict[int, Tuple[str, str]] = {}
    for raw in raw_verdicts:
        index, verdict, evidence = parse_verdict_arg(raw, total)
        if index in seen:
            raise ValueError(
                f"節 {index} に判定が 2 回出されています "
                f"('{seen[index][0]}' と '{verdict}')。1 節につき 1 つにしてください")
        seen[index] = (verdict, evidence)

    missing = [i for i in range(1, total + 1) if i not in seen]
    if missing:
        lines = "\n".join(
            f"  {i}. {clauses[i - 1]}" for i in missing)
        raise ValueError(
            f"受入条件 {total} 節のうち {len(missing)} 節に判定がありません。"
            f"未達でよいので、各節に met / partial / not-met を出してください "
            f"(隠さないことが目的で、未達は done を止めません):\n{lines}")

    items = []
    for i in range(1, total + 1):
        verdict, evidence = seen[i]
        items.append({"index": i, "clause": clauses[i - 1],
                      "verdict": verdict, "evidence": evidence})
    return {"state": "adjudicated", "clause_count": total,
            "split_confidence": confidence, "clauses": items}


def unmet_clauses(adjudication: Optional[Dict]) -> List[Dict]:
    if not isinstance(adjudication, dict):
        return []
    return [c for c in adjudication.get("clauses") or []
            if c.get("verdict") != "met"]


def format_adjudication_warning(adjudication: Optional[Dict]) -> str:
    if not isinstance(adjudication, dict):
        return ""
    lines = []
    state = adjudication.get("state")

    if state == WAIVED:
        lines.append("⚠ 受入条件の節ごとの判定を出さずに完了しました "
                     f"({adjudication.get('clause_count', 0)} 節が未照合のまま)")
        reason = adjudication.get("waive_reason")
        if reason:
            lines.append(f"      理由: {reason}")
        lines.append("  → 照合が要るなら、誰がいつ行うかを決めてください。")

    unmet = unmet_clauses(adjudication)
    if unmet:
        lines.append("⚠ 受入条件のうち満たされていない節があります (記録に残しました):")
        for c in unmet:
            lines.append(f"  {c['index']}. [{c['verdict']}] {c['clause']}")
            if c.get("evidence"):
                lines.append(f"      根拠: {c['evidence']}")
        lines.append("  → 残作業を follow-up タスクとして起票することを検討してください。")

    if adjudication.get("split_confidence") == UNCERTAIN:
        lines.append("⚠ 受入条件の節の切り出しに確信が持てません "
                     "(番号による列挙が規則的でないため、割らずに 1 節として扱いました)")
        lines.append("  → 判定が受入条件の全体を覆っているか、文面を読んで確かめてください。")

    return "\n".join(lines)


def format_unmet_warning(adjudication: Optional[Dict]) -> str:
    return format_adjudication_warning(adjudication)
