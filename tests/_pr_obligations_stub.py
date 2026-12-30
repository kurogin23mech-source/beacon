import review_spine

DEFAULT_HEAD = "5" * 40


def obligations(*, head_sha=DEFAULT_HEAD, owed=None, satisfied=None,
                resolved=True, pr_state="OPEN", head_error="",
                pr_number="", pr_repo="", **overrides):
    required = review_spine.required_pr_open_review_types()
    if owed is None and satisfied is None:
        _satisfied, _owed = list(required), []
    elif owed is None:
        _satisfied = [t for t in required if t in (satisfied or [])]
        _owed = [t for t in required if t not in _satisfied]
    else:
        _owed = [t for t in required if t in owed]
        _satisfied = ([t for t in required if t in (satisfied or [])]
                      if satisfied is not None
                      else [t for t in required if t not in _owed])

    base = review_spine.derive_pr_review_obligations(
        required=required,
        performed=[{"review_type": t, "reviewed_sha": head_sha,
                    "sha_pinned": True} for t in _satisfied],
        skipped=[],
        head_sha=head_sha if resolved else "",
    )
    base.update({
        "head_error": head_error,
        "pr_state": pr_state,
        "resolved": bool(resolved),
        "provenance": [{"review_type": t, "reviewed_sha": head_sha,
                        "pr_repo": pr_repo, "recorded_by": "stub",
                        "recorded_at": "2026-11-05T00:00:00Z",
                        "recorded_in_cwd": "/stub", "shared": True}
                       for t in _satisfied],
        "pr_number": str(pr_number or ""),
        "pr_repo": str(pr_repo or ""),
    })
    base.update(overrides)
    import commands_shared
    if "passed" not in overrides:
        base["passed"] = commands_shared._review_gate_passed(base)
    if "blocking" not in overrides:
        base["blocking"] = commands_shared.review_blocking_types(base)
    return base


def install(monkeypatch, module, **kwargs):
    ob = obligations(**kwargs)
    monkeypatch.setattr(module, "pr_review_obligations",
                        lambda pr_number, pr_repo="", **kw: ob, raising=False)
    return ob


def install_satisfied_at(monkeypatch, module, sha):
    import review_spine

    def fake(pr_number, pr_repo="", *, head_sha=None):
        if head_sha == sha:
            return obligations(head_sha=sha)
        return obligations(head_sha=head_sha or "", resolved=bool(head_sha),
                           owed=review_spine.required_pr_open_review_types(),
                           satisfied=[])

    monkeypatch.setattr(module, "pr_review_obligations", fake)
    return fake
