from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

from fastapi import HTTPException

import trailnode


def test_parse_ref_no_version_no_branch():
    out = trailnode._parse_capability_ref("acme/foo")
    assert out == {
        "org_slug": "acme",
        "name": "foo",
        "branch": None,
        "version": None,
    }


def test_parse_ref_pinned_legacy_semver():
    out = trailnode._parse_capability_ref("acme/foo@0.12.0")
    assert out == {
        "org_slug": "acme",
        "name": "foo",
        "branch": None,
        "version": "0.12.0",
    }


def test_parse_ref_pinned_ms8_date_version():
    out = trailnode._parse_capability_ref("acme/foo@2026-06-06.3")
    assert out == {
        "org_slug": "acme",
        "name": "foo",
        "branch": None,
        "version": "2026-06-06.3",
    }


def test_parse_ref_branch_latest():
    out = trailnode._parse_capability_ref("acme/foo:bob")
    assert out == {
        "org_slug": "acme",
        "name": "foo",
        "branch": "bob",
        "version": None,
    }


def test_parse_ref_branch_pinned():
    out = trailnode._parse_capability_ref("acme/foo:bob@2026-06-06.2")
    assert out == {
        "org_slug": "acme",
        "name": "foo",
        "branch": "bob",
        "version": "2026-06-06.2",
    }


def test_parse_ref_rejects_uppercase_org():
    with pytest.raises(HTTPException) as exc:
        trailnode._parse_capability_ref("ACME/foo")
    assert exc.value.status_code == 400


def test_parse_ref_rejects_invalid_branch_chars():
    with pytest.raises(HTTPException) as exc:
        trailnode._parse_capability_ref("acme/foo:Bob")
    assert exc.value.status_code == 400


def test_parse_ref_rejects_malformed_version():
    with pytest.raises(HTTPException) as exc:
        trailnode._parse_capability_ref("acme/foo@whatever")
    assert exc.value.status_code == 400


def test_parse_ref_rejects_missing_name():
    with pytest.raises(HTTPException) as exc:
        trailnode._parse_capability_ref("acme/")
    assert exc.value.status_code == 400


def test_sanitize_branch_identity_simple_email():
    assert trailnode._sanitize_branch_identity("alice@example.com") == "alice"


def test_sanitize_branch_identity_normalizes_case():
    assert trailnode._sanitize_branch_identity("Alice@Example.com") == "alice"


def test_sanitize_branch_identity_replaces_dots_with_hyphens():
    assert (
        trailnode._sanitize_branch_identity("alice.smith@example.com")
        == "alice-smith"
    )


def test_sanitize_branch_identity_collapses_runs_of_hyphens():
    assert (
        trailnode._sanitize_branch_identity("alice+tag.x@example.com")
        == "alice-tag-x"
    )


def test_sanitize_branch_identity_strips_edge_hyphens():
    assert trailnode._sanitize_branch_identity(".alice.@example.com") == "alice"


def test_sanitize_branch_identity_empty_email():
    assert trailnode._sanitize_branch_identity("") == "anon"


def test_sanitize_branch_identity_all_invalid_chars():
    assert trailnode._sanitize_branch_identity("...@example.com") == "anon"


def test_compute_next_version_empty_history():
    assert (
        trailnode._compute_next_version_from_existing("2026-06-06", [])
        == "2026-06-06.1"
    )


def test_compute_next_version_continues_same_day_sequence():
    assert (
        trailnode._compute_next_version_from_existing(
            "2026-06-06", ["2026-06-06.1", "2026-06-06.2"]
        )
        == "2026-06-06.3"
    )


def test_compute_next_version_ignores_other_dates():
    assert (
        trailnode._compute_next_version_from_existing(
            "2026-06-06", ["2026-06-05.7", "2026-06-04.9"]
        )
        == "2026-06-06.1"
    )


def test_compute_next_version_ignores_legacy_semver():
    assert (
        trailnode._compute_next_version_from_existing(
            "2026-06-06", ["0.12.0", "0.11.1-rc.1"]
        )
        == "2026-06-06.1"
    )


def test_compute_next_version_max_not_count():
    assert (
        trailnode._compute_next_version_from_existing(
            "2026-06-06", ["2026-06-06.1", "2026-06-06.5"]
        )
        == "2026-06-06.6"
    )


def test_compute_next_version_skips_malformed_tail():
    assert (
        trailnode._compute_next_version_from_existing(
            "2026-06-06", ["2026-06-06.broken", "2026-06-06.2"]
        )
        == "2026-06-06.3"
    )


def test_slug_for_trunk_matches_legacy_shape():
    assert (
        trailnode._slug_for("acme", "foo", None, "2026-06-06.1")
        == "acme__foo__2026-06-06.1"
    )


def test_slug_for_branch_has_branch_marker():
    slug = trailnode._slug_for("acme", "foo", "bob", "2026-06-06.1")
    assert slug == "acme__foo__b__bob__2026-06-06.1"
    assert "__b__" in slug


def test_gcs_object_key_for_trunk_unchanged():
    assert (
        trailnode._gcs_object_key_for("acme", "foo", None, "2026-06-06.1")
        == f"{trailnode._GCS_PREFIX}acme/foo/2026-06-06.1.tar.gz"
    )


def test_gcs_object_key_for_branch_uses_branches_subpath():
    assert (
        trailnode._gcs_object_key_for("acme", "foo", "bob", "2026-06-06.1")
        == f"{trailnode._GCS_PREFIX}acme/foo/branches/bob/2026-06-06.1.tar.gz"
    )


def test_version_pattern_date_accepts_canonical_form():
    assert trailnode._VERSION_PATTERN_DATE.match("2026-06-06.1") is not None
    assert trailnode._VERSION_PATTERN_DATE.match("2026-12-31.999") is not None


def test_version_pattern_date_rejects_semver():
    assert trailnode._VERSION_PATTERN_DATE.match("0.12.0") is None
    assert trailnode._VERSION_PATTERN_DATE.match("2026-06-06") is None


def test_version_pattern_legacy_accepts_semver():
    assert trailnode._VERSION_PATTERN_LEGACY.match("0.12.0") is not None
    assert trailnode._VERSION_PATTERN_LEGACY.match("1.0.0-rc.1") is not None
