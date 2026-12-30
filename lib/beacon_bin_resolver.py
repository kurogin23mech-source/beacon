from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field, asdict
from pathlib import Path


_HARD_FAIL_PATH_CODES = (
    "selected-version-too-old",
    "bus-sessions-unavailable",
)
_SOFT_WARN_PATH_CODES = (
    "multiple-binaries",
)
_INTERNAL_CODES = (
    "doctor-json-unavailable",
    "candidate-not-executable",
)


@dataclass
class ProbeResult:
    bin_path: str
    source: str
    json_ok: bool
    version_raw: str = ""
    path_signals: list = field(default_factory=list)
    missing_subcommands: tuple = ()
    error: str = ""


@dataclass
class ResolutionResult:
    verdict: str
    selected_bin: str
    selected_source: str
    hard_fail_codes: list = field(default_factory=list)
    soft_warn_codes: list = field(default_factory=list)
    advice: str = ""
    candidates_probed: list = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["candidates_probed"] = [asdict(p) if not isinstance(p, dict) else p
                                  for p in self.candidates_probed]
        return d


def _resolve_candidates(env_bin: str, install_root: str, allow_path_fallback: bool) -> list:
    candidates = []
    if env_bin:
        candidates.append((str(Path(env_bin)), "env"))
    if install_root:
        repo_bin = str(Path(install_root) / "bin" / "beacon")
        if repo_bin not in [c[0] for c in candidates]:
            candidates.append((repo_bin, "install_root"))
    if allow_path_fallback:
        bare = shutil.which("beacon")
        if bare and bare not in [c[0] for c in candidates]:
            candidates.append((bare, "path"))
    return candidates


def _parse_version_tuple(raw: str):
    import re
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", raw or "")
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _probe_candidate(bin_path: str, source: str, timeout: float = 5.0) -> ProbeResult:
    result = ProbeResult(bin_path=bin_path, source=source, json_ok=False)
    if not Path(bin_path).is_file() or not os.access(bin_path, os.X_OK):
        result.error = "candidate-not-executable"
        return result
    try:
        version_proc = subprocess.run(
            [bin_path, "--version"],
            capture_output=True, text=True, timeout=timeout,
        )
        result.version_raw = (version_proc.stdout or "").strip()
    except Exception as exc:
        result.error = f"version-probe-failed: {exc}"
        return result

    missing_subs = []
    for sub in ("bus", "sessions"):
        try:
            r = subprocess.run(
                [bin_path, sub, "--help"],
                capture_output=True, text=True, timeout=timeout,
            )
            combined = (r.stdout or "") + (r.stderr or "")
            if "Unknown command" in combined:
                missing_subs.append(sub)
        except Exception:
            continue
    result.missing_subcommands = tuple(missing_subs)

    try:
        doctor_proc = subprocess.run(
            [bin_path, "doctor", "--json"],
            capture_output=True, text=True, timeout=timeout,
        )
    except Exception as exc:
        result.error = f"doctor-probe-failed: {exc}"
        return result
    stdout = doctor_proc.stdout or ""
    try:
        parsed = json.loads(stdout.strip().splitlines()[-1]) if stdout.strip() else {}
    except (json.JSONDecodeError, IndexError):
        result.error = "doctor-json-unavailable"
        return result
    if not isinstance(parsed, dict) or "signals" not in parsed:
        result.error = "doctor-json-unavailable"
        return result
    result.json_ok = True
    result.path_signals = [s for s in parsed.get("signals", []) if isinstance(s, dict)]
    return result


_DEFAULT_MIN_VERSION = (0, 30, 0)


def _categorise_signals(probe: ProbeResult) -> tuple:
    hard, soft = [], []
    if probe.missing_subcommands:
        hard.append("bus-sessions-unavailable")
    parsed = _parse_version_tuple(probe.version_raw)
    if parsed is not None and parsed < _DEFAULT_MIN_VERSION:
        hard.append("selected-version-too-old")
    if probe.error == "doctor-json-unavailable":
        soft.append("doctor-json-unavailable")
    for sig in probe.path_signals:
        code = sig.get("code")
        if code in _SOFT_WARN_PATH_CODES:
            soft.append(code)
    return hard, soft


_SOFT_CODE_DESCRIPTIONS = {
    "multiple-binaries": (
        "other beacon binaries exist on PATH (cosmetic; primary is fine)"
    ),
    "doctor-json-unavailable": (
        "selected beacon does not understand `doctor --json`"
        " (usable, but PATH-health observability is degraded)"
    ),
}


def _describe_soft_code(code: str) -> str:
    return _SOFT_CODE_DESCRIPTIONS.get(code, code)


def _format_advice(verdict: str, selected_bin: str, hard_codes: list, soft_codes: list) -> str:
    if verdict == "no-candidate":
        return ("No usable `beacon` binary found. Set BEACON_BIN to an absolute"
                " path of a recent install (v0.30.0+), or add bin/ to PATH.")
    if verdict == "hard_fail":
        joined = ", ".join(hard_codes) if hard_codes else "doctor-json-unavailable"
        return (f"Selected beacon at {selected_bin} cannot be used ({joined})."
                f" Set BEACON_BIN to an absolute path of a recent install"
                f" (v0.30.0+) and re-run.")
    if verdict == "soft_warn":
        if soft_codes:
            notes = "; ".join(f"{c}: {_describe_soft_code(c)}" for c in soft_codes)
            return (f"Selected beacon at {selected_bin} is usable. Note: {notes}.")
        return f"Selected beacon at {selected_bin} is usable."
    return f"Selected beacon at {selected_bin} is healthy."


def resolve_beacon_bin(
    env_bin: str = "",
    install_root: str = "",
    allow_path_fallback: bool = True,
) -> ResolutionResult:
    env_bin = env_bin or os.environ.get("BEACON_BIN", "")
    candidates = _resolve_candidates(env_bin, install_root, allow_path_fallback)
    probes = []
    selected = None
    selected_source = ""

    for bin_path, source in candidates:
        probe = _probe_candidate(bin_path, source)
        probes.append(probe)
        if probe.error == "candidate-not-executable":
            continue
        hard, _soft = _categorise_signals(probe)
        if hard:
            continue
        selected = probe
        selected_source = source
        break

    if selected is None:
        best_partial = next(
            (p for p in probes if p.error != "candidate-not-executable"),
            None,
        )
        if best_partial is None:
            verdict = "no-candidate"
            advice = _format_advice(verdict, "", [], [])
            return ResolutionResult(
                verdict=verdict, selected_bin="", selected_source="",
                advice=advice,
                candidates_probed=[asdict(p) for p in probes],
            )
        hard, soft = _categorise_signals(best_partial)
        verdict = "hard_fail"
        advice = _format_advice(verdict, best_partial.bin_path, hard, soft)
        return ResolutionResult(
            verdict=verdict,
            selected_bin=best_partial.bin_path,
            selected_source=best_partial.source,
            hard_fail_codes=hard,
            soft_warn_codes=soft,
            advice=advice,
            candidates_probed=[asdict(p) for p in probes],
        )

    hard, soft = _categorise_signals(selected)
    verdict = "soft_warn" if soft else "ok"
    advice = _format_advice(verdict, selected.bin_path, hard, soft)
    return ResolutionResult(
        verdict=verdict,
        selected_bin=selected.bin_path,
        selected_source=selected_source,
        hard_fail_codes=hard,
        soft_warn_codes=soft,
        advice=advice,
        candidates_probed=[asdict(p) for p in probes],
    )


__all__ = ["resolve_beacon_bin", "ResolutionResult", "ProbeResult"]
