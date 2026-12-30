from __future__ import annotations

from typing import Callable, Iterable, Union


ProjectRows = Iterable[dict]
ProjectLister = Union[Callable[[], ProjectRows], ProjectRows, None]


def _materialise(db_or_lister: ProjectLister) -> list[dict]:
    if db_or_lister is None:
        return []
    if callable(db_or_lister):
        try:
            rows = db_or_lister()
        except Exception:
            return []
    else:
        rows = db_or_lister
    try:
        return [r for r in rows if isinstance(r, dict)]
    except Exception:
        return []


def resolve_project_ref(
    ref: str,
    *,
    db_or_lister: ProjectLister = None,
) -> str:
    if not ref:
        return ref
    rows = _materialise(db_or_lister)
    if not rows:
        return ref
    ids = [(r.get("project_id") or "").strip() for r in rows]
    ids = [pid for pid in ids if pid]
    if ref in ids:
        return ref
    prefix = f"{ref}-"
    matches = [pid for pid in ids if pid.startswith(prefix)]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(
            f"project ref {ref!r} is ambiguous — matches "
            f"{len(matches)} projects: {sorted(matches)!r}. "
            "Pass the full project_id to disambiguate."
        )
    return ref


def try_resolve_project_ref(
    ref: str,
    *,
    db_or_lister: ProjectLister = None,
) -> str:
    try:
        return resolve_project_ref(ref, db_or_lister=db_or_lister)
    except ValueError:
        return ref


__all__ = ["resolve_project_ref", "try_resolve_project_ref"]
