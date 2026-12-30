import ast
import os

import capability_ledger as cl
import importlib.util

_CHK_PATH = os.path.join(os.path.dirname(__file__), "..", "scripts",
                         "check-capability-scope.py")
_spec = importlib.util.spec_from_file_location("check_capability_scope", _CHK_PATH)
chk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chk)


def test_every_live_verb_is_classified():
    rec = cl.reconcile()
    assert rec["unclassified"] == [], (
        "unclassified verbs (give the noun a scope in _NOUN_SCOPE): "
        + ", ".join(rec["unclassified"]))


def test_every_skill_is_classified():
    rec = cl.reconcile_skills()
    assert rec["unclassified"] == [], (
        "unclassified skills (give a scope in _SKILL_SCOPE / _SKILL_PREFIX_SCOPE): "
        + ", ".join(rec["unclassified"]))


def test_key_skills_have_expected_scope():
    assert cl.skill_scope_of("beacon-sales-email") == "L3"
    assert cl.skill_scope_of("beacon-task") == "L3"
    assert cl.skill_scope_of("beacon-session-start") == "L1"
    assert cl.skill_scope_of("beacon-map") == "L2"
    assert cl.skill_scope_of("_beacon-spec-methodology") == "L1"


def test_review_split_dev_instruments_vs_neutral_plumbing():
    assert cl.scope_of("review_context") == "L2"
    assert cl.skill_scope_of("beacon-review") == "L2"
    assert cl.skill_scope_of("beacon-review-run") == "L2"
    for instrument in ("ax-review", "philosophy-review", "maintainability-review"):
        assert cl.skill_scope_of(instrument) == "L3", instrument
        assert cl.skill_owner_of(instrument) == "dev", instrument


def test_dir_form_skills_are_enumerated():
    skills = cl.enumerate_skills()
    for instrument in ("ax-review", "philosophy-review", "maintainability-review"):
        assert instrument in skills, instrument


def test_ledger_uses_shared_surface_source():
    import cli_surface
    assert cl.enumerate_live_verbs() == cli_surface.enumerate_cli_verbs()


def test_key_capabilities_have_expected_scope():
    assert cl.scope_of("doc_add") == "L2"
    assert cl.scope_of("doc_update") == "L2"
    assert cl.scope_of("claim_view") == "L2"
    assert cl.scope_of("status") == "L2"
    for v in ("milestone_add", "task_add", "log_finalize", "save", "sync",
              "opportunity_add", "opportunity_activity", "communication_add",
              "acquisition_list", "retro_prepare"):
        assert cl.scope_of(v) == "L2", v
    for v in ("pr_add", "account_add", "deploy", "push", "contact_add"):
        assert cl.scope_of(v) == "L3", v
    assert cl.scope_of("bus_ack") == "L1"
    assert cl.scope_of("doctor") == "L1"
    assert cl.scope_of("update") == "L1"
    assert cl.scope_of("project_export") == "L1"


def test_scope_values_are_valid():
    live = cl.enumerate_live_verbs()
    for v in live:
        assert cl.scope_of(v) in cl.SCOPE_LEVELS, v


def test_may_depend_partial_order():
    assert cl.may_depend("L2", "L1") is True
    assert cl.may_depend("L3", "L2") is True
    assert cl.may_depend("L1", "L3") is False
    assert cl.may_depend("L2", "L3") is False
    assert cl.may_depend("L2", "L2") is True
    assert cl.may_depend("L0", "L1") is True
    assert cl.may_depend("L2", "L0") is False


def test_origin_is_orthogonal_axis():
    assert cl.origin_of("doc_add") in cl.ORIGINS
    assert "L5" not in cl.SCOPE_LEVELS


def test_owner_required_only_for_l3_l4():
    assert cl.owner_required("L3") is True
    assert cl.owner_required("L4") is True
    for shared in ("L0", "L1", "L2", ""):
        assert cl.owner_required(shared) is False, shared


def test_owner_of_dispatches_by_scope():
    assert cl.owner_of("pr_add") == "dev"
    assert cl.owner_of("deploy") == "dev"
    assert cl.owner_of("account_add") == "sales"
    assert cl.owner_of("contact_add") == "sales"
    assert cl.owner_of("milestone_add") == ""
    assert cl.owner_of("task_done") == ""
    assert cl.owner_of("opportunity_add") == ""
    assert cl.owner_of("doc_add") == ""
    assert cl.owner_of("bus_ack") == ""
    assert cl.owner_of("doctor") == ""


def test_owner_values_are_valid_professions():
    for v in cl.enumerate_live_verbs():
        o = cl.owner_of(v)
        if o:
            assert o in cl.PROFESSIONS, (v, o)


def test_every_l3_l4_verb_has_owner():
    rec = cl.reconcile_ownership()
    assert rec["unowned"] == [], (
        "L3/L4 verbs with no owner (add the noun to _L3_NOUN_PROFESSION): "
        + ", ".join(rec["unowned"]))


def test_every_l3_skill_has_owner():
    rec = cl.reconcile_skills_ownership()
    assert rec["unowned"] == [], (
        "L3 skills with no owner (add to _SKILL_OWNER / _SKILL_OWNER_PREFIX): "
        + ", ".join(rec["unowned"]))


def test_skill_owner_map_has_no_stale_entries():
    stale = sorted(name for name in cl._SKILL_OWNER
                   if cl.skill_scope_of(name) != "L3")
    assert stale == [], (
        "stale _SKILL_OWNER entries (no longer L3 in _SKILL_SCOPE): "
        + ", ".join(stale))
    for prefix, _owner in cl._SKILL_OWNER_PREFIX:
        assert cl.skill_scope_of(prefix + "x") == "L3", (
            f"owner prefix {prefix!r} does not resolve to an L3 skill scope")


def test_l3_profession_map_is_in_sync_with_scope():
    l3_nouns = {n for n, s in cl._NOUN_SCOPE.items() if s == "L3"}
    owned_nouns = set(cl._L3_NOUN_PROFESSION)
    assert l3_nouns - owned_nouns == set(), (
        "L3 nouns missing a profession owner: " + ", ".join(sorted(l3_nouns - owned_nouns)))
    assert owned_nouns - l3_nouns == set(), (
        "stale _L3_NOUN_PROFESSION entries (not L3 in _NOUN_SCOPE): "
        + ", ".join(sorted(owned_nouns - l3_nouns)))


def test_skill_owner_of_representative():
    assert cl.skill_owner_of("beacon-sales-email") == "sales"
    assert cl.skill_owner_of("beacon-task") == "dev"
    assert cl.skill_owner_of("beacon-deploy") == "dev"
    assert cl.skill_owner_of("beacon-trek-execute") == ""
    assert cl.skill_owner_of("beacon-map") == ""


def test_reclassification_2026_08_03_is_pinned():
    assert cl.scope_of("master_sync_drain") == "L1"
    assert cl.scope_of("morning") == "L1"
    assert cl.scope_of("profile_list") == "L1"
    assert cl.scope_of("watch_set") == "L3"
    assert cl.owner_of("watch_set") == "sales"
    assert cl.owner_of("morning") == ""
    assert cl.owner_of("profile_list") == ""
    assert cl.owner_of("master_sync_drain") == ""


def test_ownership_is_orthogonal_to_scope_and_origin():
    assert cl.scope_of("pr_add") == "L3"
    assert cl.owner_of("pr_add") == "dev"
    assert cl.origin_of("pr_add") == "beacon-default"


def test_no_profession_shared_capability_reaches_a_concrete():
    viol = [v for v in chk.find_invariant_violations()
            if v["status"] == "new_violation"]
    assert viol == [], (
        "profession-shared (L1/L2) capabilities reaching a profession concrete: "
        + "; ".join(f"{v['verb']}[{v['scope']}]→{v['symbol']}"
                    f"{' via '+v['via'] if v['via'] else ''}" for v in viol))


def test_run_is_ok_on_real_tree():
    result = chk.run()
    assert result["ok"] is True, result


_SYNTH_DIRECT = '''
import core
def cmd_doc_synthetic():
    """A shared (doc→L2) handler that wrongly reaches the dev concrete.
    This docstring mentions core.save_entry but that must NOT be flagged."""
    data = {}
    # a comment mentioning core.find_target_milestone must also be ignored
    core.save_entry(data, ms_id="", description="x", source="auto", date="")
'''

_SYNTH_HELPER = '''
import core
def _synthetic_doc_helper(data):
    core.save_entry(data, ms_id="", description="x", source="auto", date="")
def cmd_doc_synthetic2():
    data = {}
    _synthetic_doc_helper(data)
'''

_SYNTH_ALLOWED = '''
import core
def cmd_pr_synthetic():
    # pr_* is L3 (profession-specific dev) — using the dev concrete is legit.
    # (task_* moved to L2 in e-5061 step 2, so it is no longer a valid L3 example.)
    data = {}
    core.save_entry(data, ms_id="", description="x", source="auto", date="")
'''


def _write(tmp_path, name, src):
    p = tmp_path / name
    p.write_text(src, encoding="utf-8")
    return str(p)


def test_checker_flags_a_shared_handler_calling_the_concrete(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_DIRECT)
    viol = chk.find_invariant_violations(path)
    assert len(viol) == 1, viol
    assert viol[0]["verb"] == "doc_synthetic"
    assert viol[0]["scope"] == "L2"
    assert viol[0]["symbol"] == "core.save_entry"
    assert viol[0]["via"] == ""


def test_checker_flags_concrete_via_helper(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_HELPER)
    viol = chk.find_invariant_violations(path)
    assert len(viol) == 1, viol
    assert viol[0]["verb"] == "doc_synthetic2"
    assert viol[0]["via"] == "_synthetic_doc_helper"


def test_checker_ignores_comment_and_docstring_mentions(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_DIRECT)
    viol = chk.find_invariant_violations(path)
    assert len(viol) == 1


def test_checker_allows_profession_specific_concrete_use(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_ALLOWED)
    viol = chk.find_invariant_violations(path)
    assert viol == []


_SYNTH_SALES_CONCRETE = '''
import sales_entities
def cmd_doc_synthetic3():
    # a shared (doc→L2) handler must not reach a SALES concrete either (symmetry).
    data = {}
    sales_entities.activity_add(data, "opp-1", "x")
'''


def test_checker_flags_shared_handler_reaching_sales_concrete(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_SALES_CONCRETE)
    viol = chk.find_invariant_violations(path)
    assert len(viol) == 1, viol
    assert viol[0]["verb"] == "doc_synthetic3"
    assert viol[0]["symbol"] == "sales_entities.activity_add"


def test_sales_concretes_are_in_denylist():
    assert "core.save_entry" in cl.PROFESSION_CONCRETE_SYMBOLS
    assert "sales_entities.activity_add" in cl.PROFESSION_CONCRETE_SYMBOLS


_NARROW_BY_ID_PREFIX = '''
import occupation
def collect(data):
    out = []
    for r in occupation.iter_target_records(data):
        if r["id"].startswith("ms-"):   # keeps only milestones — drops opp-/acc-
            out.append(r)
    return out
'''

_NARROW_BY_DEV_STATE = '''
import occupation
def collect(data):
    # branches on a dev-milestone review state a sales opportunity never has.
    return [r for r in occupation.iter_target_records(data)
            if r.get("status") == "observing"]
'''

_NARROW_CLEAN = '''
import occupation
def collect(data):
    # consumes the abstraction and narrows by NOTHING dev-specific — must NOT flag.
    return [r for r in occupation.iter_target_records(data)]
'''


def test_narrowing_detector_flags_id_prefix_filter(tmp_path):
    path = _write(tmp_path, "cmd_synthetic.py", _NARROW_BY_ID_PREFIX)
    hits = chk.find_iterator_narrowing(path)
    assert len(hits) == 1, hits
    assert hits[0]["signal_kind"] == "id-prefix"
    assert hits[0]["token"] == "ms-"
    assert hits[0]["status"] == "new_violation"


def test_narrowing_detector_flags_dev_state_branch(tmp_path):
    path = _write(tmp_path, "cmd_synthetic.py", _NARROW_BY_DEV_STATE)
    hits = chk.find_iterator_narrowing(path)
    assert len(hits) == 1, hits
    assert hits[0]["signal_kind"] == "dev-state"
    assert hits[0]["token"] == "observing"
    assert hits[0]["status"] == "new_violation"


_NARROW_BY_MEMBERSHIP_TUPLE = '''
import occupation
def collect(data):
    return [r for r in occupation.iter_target_records(data)
            if r.get("status") in ("observing", "approved")]
'''

_NARROW_BY_MEMBERSHIP_SET = '''
import occupation
def collect(data):
    return [r for r in occupation.iter_target_records(data)
            if r.get("status") in {"in_review"}]
'''


def test_narrowing_detector_flags_membership_in_tuple(tmp_path):
    path = _write(tmp_path, "cmd_synthetic.py", _NARROW_BY_MEMBERSHIP_TUPLE)
    signals = {(h["signal_kind"], h["token"])
               for h in chk.find_iterator_narrowing(path)}
    assert ("dev-state", "observing") in signals
    assert ("dev-state", "approved") in signals


def test_narrowing_detector_flags_membership_in_set(tmp_path):
    path = _write(tmp_path, "cmd_synthetic.py", _NARROW_BY_MEMBERSHIP_SET)
    signals = {(h["signal_kind"], h["token"])
               for h in chk.find_iterator_narrowing(path)}
    assert ("dev-state", "in_review") in signals


def test_dev_narrowing_vocab_is_derived_from_valid_statuses():
    import core
    assert cl.DEV_NARROWING_STATE_VOCAB == (
        frozenset(core.VALID_STATUSES) - cl.SHARED_CROSS_CLASS_STATES)
    assert cl.SHARED_CROSS_CLASS_STATES <= frozenset(core.VALID_STATUSES)


def test_narrowing_detector_passes_clean_consumer(tmp_path):
    path = _write(tmp_path, "cmd_synthetic.py", _NARROW_CLEAN)
    assert chk.find_iterator_narrowing(path) == []


def test_narrowing_detector_ignores_comment_and_docstring(tmp_path):
    src = ('import occupation\n'
           'def collect(data):\n'
           '    """mentions ms- and observing but does not narrow."""\n'
           '    # r["id"].startswith("ms-") in a comment must be ignored\n'
           '    return list(occupation.iter_target_records(data))\n')
    path = _write(tmp_path, "cmd_synthetic.py", src)
    assert chk.find_iterator_narrowing(path) == []


def test_narrowing_prefixes_are_derived_from_work_model():
    prefixes = set(chk._target_id_prefixes())
    assert {"ms-", "op-", "opp-", "acc-", "acq-"} <= prefixes


def test_real_tree_has_no_iterator_narrowing():
    result = chk.run()
    assert result["new_iterator_narrowing"] == [], result["new_iterator_narrowing"]


def test_new_narrowing_fails_the_ok_verdict(tmp_path, monkeypatch):
    path = _write(tmp_path, "cmd_synthetic.py", _NARROW_BY_ID_PREFIX)
    monkeypatch.setattr(chk, "_arm_scanned_paths", lambda arm_path="": [path])
    result = chk.run()
    assert result["ok"] is False
    assert any(n["signal_kind"] == "id-prefix"
               for n in result["new_iterator_narrowing"])


def test_reviewed_narrowing_makes_it_legitimate(tmp_path, monkeypatch):
    path = _write(tmp_path, "cmd_synthetic.py", _NARROW_BY_ID_PREFIX)
    before = chk.find_iterator_narrowing(path)
    assert before[0]["status"] == "new_violation"
    monkeypatch.setattr(cl, "REVIEWED_LEGITIMATE_ITERATOR_NARROWING",
                        {("cmd_synthetic", "ms-"): "startswith on a git ref, not a Target id"})
    after = chk.find_iterator_narrowing(path)
    assert len(after) == 1 and after[0]["status"] == "reviewed_correct", after
    assert after[0]["advice"] == "startswith on a git ref, not a Target id"
    assert "iter_target_records" not in after[0]["advice"]


def test_reviewed_narrowing_wins_over_debt(tmp_path, monkeypatch):
    path = _write(tmp_path, "cmd_synthetic.py", _NARROW_BY_ID_PREFIX)
    monkeypatch.setattr(cl, "KNOWN_ITERATOR_NARROWING", frozenset({("cmd_synthetic", "ms-")}))
    monkeypatch.setattr(cl, "REVIEWED_LEGITIMATE_ITERATOR_NARROWING",
                        {("cmd_synthetic", "ms-"): "not a Target narrowing"})
    after = chk.find_iterator_narrowing(path)
    assert after[0]["status"] == "reviewed_correct", after


def test_narrowing_debt_and_reviewed_are_disjoint():
    overlap = set(cl.KNOWN_ITERATOR_NARROWING) & set(cl.REVIEWED_LEGITIMATE_ITERATOR_NARROWING)
    assert overlap == set(), f"a narrowing is both debt and reviewed: {overlap}"


def test_every_detected_narrowing_is_classified():
    for n in chk.find_iterator_narrowing():
        assert n["status"] in ("pending_debt", "reviewed_correct"), (
            f"un-classified narrowing: {n}")


def test_no_stale_narrowing_allowlist_entries():
    detected = {(n["module"], n["token"]) for n in chk.find_iterator_narrowing()}
    stale_debt = sorted(cl.KNOWN_ITERATOR_NARROWING - detected)
    assert not stale_debt, (
        "pending narrowing entries no longer detected (delete them — the module was "
        "routed through the manifest): " + ", ".join(f"{s}→{t}" for s, t in stale_debt))
    stale_reviewed = sorted(set(cl.REVIEWED_LEGITIMATE_ITERATOR_NARROWING) - detected)
    assert not stale_reviewed, (
        "reviewed-legitimate narrowing entries no longer detected (delete them — the "
        "read was refactored away): " + ", ".join(f"{s}→{t}" for s, t in stale_reviewed))


def test_run_family_keys_are_symmetric():
    result = chk.run()
    families = result["families"]
    assert families == ["symbol", "collection", "arm", "iterator_narrowing"], families
    for fam in families:
        for status in ("all", "new", "pending", "reviewed"):
            key = f"{status}_{fam}"
            assert key in result, f"missing unified family key: {key}"
            assert isinstance(result[key], list), f"{key} must be a list, got {type(result[key])}"
    assert result["reviewed_symbol"] == []
    for fam in families:
        parts = (len(result[f"new_{fam}"]) + len(result[f"pending_{fam}"])
                 + len(result[f"reviewed_{fam}"]))
        assert len(result[f"all_{fam}"]) == parts, (
            f"all_{fam} is not the union of new/pending/reviewed")


def test_families_list_is_derived_not_hardcoded():
    assert chk._REACH_NARROWING_FAMILIES == tuple(chk._RATCHET_SCAN) + ("iterator_narrowing",)
    assert set(chk._RATCHET_SCAN) == set(cl.RATCHET_FAMILIES)


def test_classify_narrowing_precedence_and_evidence():
    site, tok = "cmd_synthetic", "ms-"
    assert cl.classify_narrowing(site, tok) == ("new_violation", None)


def test_classify_narrowing_reads_current_allowlist(monkeypatch):
    site, tok = "cmd_synthetic", "ms-"
    monkeypatch.setattr(cl, "KNOWN_ITERATOR_NARROWING", frozenset({(site, tok)}))
    assert cl.classify_narrowing(site, tok) == ("pending_debt", None)
    monkeypatch.setattr(cl, "REVIEWED_LEGITIMATE_ITERATOR_NARROWING",
                        {(site, tok): "not a Target narrowing"})
    status, evidence = cl.classify_narrowing(site, tok)
    assert status == "reviewed_correct" and evidence == "not a Target narrowing"


def test_no_new_collection_coupling_on_real_tree():
    result = chk.run()
    new = result["new_collection"]
    assert new == [], (
        "NEW profession-collection coupling — route it through the abstraction "
        "occupation.iter_target_records(data) (see the KNOWN_COLLECTION_COUPLING "
        "comment: never add a new entry to silence a fresh violation): "
        + "; ".join(f"{c['verb']}[{c['scope']}]→data['{c['collection']}']"
                    f"{' via '+c['via'] if c['via'] else ''}" for c in new))


def test_every_detected_coupling_is_classified():
    coupling = chk.find_collection_coupling()
    for c in coupling:
        assert c["status"] in ("pending_debt", "reviewed_correct"), (
            f"un-classified coupling: {c}")


def test_no_stale_collection_allowlist_entries():
    detected = {(c["verb"], c["collection"]) for c in chk.find_collection_coupling()}
    stale_debt = sorted(cl.KNOWN_COLLECTION_COUPLING - detected)
    assert not stale_debt, (
        "pending-debt entries no longer detected (delete them — remediated): "
        + ", ".join(f"{v}→{coll}" for v, coll in stale_debt))
    stale_legit = sorted(set(cl.REVIEWED_LEGITIMATE_COLLECTION_READS) - detected)
    assert not stale_legit, (
        "reviewed-legitimate entries no longer detected (delete them — the read "
        "was refactored away): " + ", ".join(f"{v}→{coll}" for v, coll in stale_legit))


def test_debt_and_legitimate_are_disjoint():
    overlap = set(cl.KNOWN_COLLECTION_COUPLING) & set(cl.REVIEWED_LEGITIMATE_COLLECTION_READS)
    assert overlap == set(), f"a read is both debt and legitimate: {overlap}"


def test_no_l0_verb_in_shipped_distribution(monkeypatch):
    assert cl.shipped_l0_verbs() == [], cl.shipped_l0_verbs()
    assert chk.run()["l0_distribution_leak"] == []
    monkeypatch.setitem(cl._NOUN_SCOPE, "doctor", "L0")
    assert "doctor" in cl.shipped_l0_verbs()
    assert chk.run()["ok"] is False


def test_no_l0_skill_in_shipped_distribution(monkeypatch):
    assert cl.shipped_l0_skills() == [], cl.shipped_l0_skills()
    assert chk.run()["l0_skill_distribution_leak"] == []
    monkeypatch.setitem(cl._SKILL_SCOPE, "beacon-drift-check", "L0")
    assert "beacon-drift-check" in cl.shipped_l0_skills()
    assert chk.run()["ok"] is False


def test_beacon_drift_check_is_l1_universal_install_drift(monkeypatch):
    assert cl.skill_scope_of("beacon-drift-check") == "L1"


def test_no_new_symbol_reach_on_real_tree():
    result = chk.run()
    new = result["new_symbol"]
    assert new == [], (
        "NEW profession symbol reach — route it through "
        "occupation.record_target_entry (never add a KNOWN_SYMBOL_REACH entry to "
        "silence a fresh violation): "
        + "; ".join(f"{v['verb']}[{v['scope']}]→{v['symbol']}"
                    f"{' via '+v['via'] if v['via'] else ''}" for v in new))


def test_symbol_reach_allowlist_makes_a_reach_pending(tmp_path, monkeypatch):
    path = _write(tmp_path, "commands.py", _SYNTH_DIRECT)
    before = chk.find_invariant_violations(path)
    assert before[0]["status"] == "new_violation"
    monkeypatch.setattr(cl, "KNOWN_SYMBOL_REACH",
                        {("doc_synthetic", "core.save_entry")})
    after = chk.find_invariant_violations(path)
    assert len(after) == 1 and after[0]["status"] == "pending_debt", after


def test_no_stale_symbol_reach_allowlist_entries():
    detected = {(v["verb"], v["symbol"]) for v in chk.find_invariant_violations()}
    stale = sorted(cl.KNOWN_SYMBOL_REACH - detected)
    assert not stale, (
        "pending symbol-reach entries no longer detected (delete them — the "
        "handler was abstracted): " + ", ".join(f"{v}→{s}" for v, s in stale))


_SYNTH_ARM_READ = '''
import occupation
def collect_synthetic(data):
    """A shared-frame aggregator that walks Targets through the abstraction but
    then reads the dev `entries` arm directly. The docstring mentions entries but
    only the real read must be flagged (AST, not grep)."""
    out = []
    for tgt in occupation.iter_target_records(data):
        for e in tgt.get("entries", []):   # <- arm-name coupling
            out.append(e)
    return out
'''

_SYNTH_ARM_WRITE = '''
def build(data):
    # a WRITE to a same-named local key is not a reach into a Target record and
    # must not be a false positive (LOAD-only Subscript guard).
    result = {}
    result["entries"] = []
    return result
'''


def test_no_new_arm_coupling_on_real_tree():
    result = chk.run()
    new = result["new_arm"]
    assert new == [], (
        "NEW profession arm coupling — route it through "
        "occupation.profession_manifest evidence_arms / work_item_arm (never add a "
        "KNOWN_ARM_REACH entry to silence a fresh read): "
        + "; ".join(f"{a['site']}→tgt['{a['arm']}'] @ {a['file']}:{a['lineno']}"
                    for a in new))


def test_every_detected_arm_read_is_classified():
    for a in chk.find_arm_coupling():
        assert a["status"] in ("pending_debt", "reviewed_correct"), (
            f"un-classified arm read: {a}")


def test_no_stale_arm_reach_allowlist_entries():
    detected = {(a["site"], a["arm"]) for a in chk.find_arm_coupling()}
    stale_debt = sorted(cl.KNOWN_ARM_REACH - detected)
    assert not stale_debt, (
        "pending arm-reach entries no longer detected (delete them — the module "
        "was routed through profession_manifest): "
        + ", ".join(f"{s}→{arm}" for s, arm in stale_debt))
    stale_reviewed = sorted(set(cl.REVIEWED_LEGITIMATE_ARM_READS) - detected)
    assert not stale_reviewed, (
        "reviewed-legitimate arm entries no longer detected (delete them — the read "
        "was refactored away): " + ", ".join(f"{s}→{arm}" for s, arm in stale_reviewed))


def test_registered_arm_reads_are_the_detected_debt():
    by_key = {(a["site"], a["arm"]): a["status"] for a in chk.find_arm_coupling()}
    assert by_key.get(("session_log", "entries")) == "pending_debt"
    assert ("session_log", "entries") in cl.KNOWN_ARM_REACH
    assert by_key.get(("cmd_project", "entries")) is None
    assert ("cmd_project", "entries") not in cl.KNOWN_ARM_REACH


def test_checker_flags_a_shared_frame_arm_read(tmp_path):
    path = _write(tmp_path, "aggregator.py", _SYNTH_ARM_READ)
    hits = chk.find_arm_coupling(path)
    assert len(hits) == 1, hits
    assert hits[0]["site"] == "aggregator"
    assert hits[0]["arm"] == "entries"
    assert hits[0]["status"] == "new_violation"


def test_arm_scan_ignores_a_write_to_a_same_named_local(tmp_path):
    path = _write(tmp_path, "builder.py", _SYNTH_ARM_WRITE)
    assert chk.find_arm_coupling(path) == []


def test_arm_reach_allowlist_makes_a_read_pending(tmp_path, monkeypatch):
    path = _write(tmp_path, "aggregator.py", _SYNTH_ARM_READ)
    before = chk.find_arm_coupling(path)
    assert before[0]["status"] == "new_violation"
    monkeypatch.setattr(cl, "KNOWN_ARM_REACH", {("aggregator", "entries")})
    after = chk.find_arm_coupling(path)
    assert len(after) == 1 and after[0]["status"] == "pending_debt", after


def test_profession_arms_cover_decomposition():
    import occupation
    declared = {arm
                for spec in occupation.TARGET_DECOMPOSITION.values()
                for arm in spec["arms"]}
    missing = sorted(declared - set(cl.PROFESSION_CONCRETE_ARMS))
    assert not missing, (
        "profession Target arms not in PROFESSION_CONCRETE_ARMS (add them so a "
        "shared aggregator reading them is policed): " + ", ".join(missing))


def test_arm_scan_population_is_machine_derived():
    pop = set(chk.arm_scanned_modules())
    assert {"session_log", "cmd_project"} <= pop, pop
    assert "occupation" not in pop, (
        "occupation.py (the arm-registry definer) must be excluded from the scan")


def test_no_iter_target_records_caller_escapes_the_arm_scan():
    import ast
    import glob
    lib = os.path.join(os.path.dirname(__file__), "..", "lib")
    callers = set()
    for p in glob.glob(os.path.join(lib, "*.py")):
        tree = ast.parse(open(p, encoding="utf-8").read())
        if chk._calls_iter_target_records(tree):
            callers.add(os.path.splitext(os.path.basename(p))[0])
    scanned = set(chk.arm_scanned_modules())
    excluded = {os.path.splitext(m)[0] for m in chk._ARM_SCAN_EXCLUDE}
    escaped = sorted(callers - scanned - excluded)
    assert not escaped, (
        "iter_target_records callers escaping the arm scan (they will not be checked "
        "for a hardcoded arm read — add to the population or _ARM_SCAN_EXCLUDE with a "
        "rationale): " + ", ".join(escaped))


def test_reviewed_arm_read_makes_a_read_legitimate(tmp_path, monkeypatch):
    path = _write(tmp_path, "aggregator.py", _SYNTH_ARM_READ)
    before = chk.find_arm_coupling(path)
    assert before[0]["status"] == "new_violation"
    monkeypatch.setattr(cl, "REVIEWED_LEGITIMATE_ARM_READS",
                        {("aggregator", "entries"): "L1 operation entries, not a Target arm"})
    after = chk.find_arm_coupling(path)
    assert len(after) == 1 and after[0]["status"] == "reviewed_correct", after
    assert after[0]["advice"] == "L1 operation entries, not a Target arm"


def test_arm_debt_and_reviewed_are_disjoint():
    overlap = set(cl.KNOWN_ARM_REACH) & set(cl.REVIEWED_LEGITIMATE_ARM_READS)
    assert overlap == set(), f"an arm read is both debt and reviewed: {overlap}"


def test_reviewed_correct_reads_are_classified_correctly():
    by_key = {(c["verb"], c["collection"]): c["status"]
              for c in chk.find_collection_coupling()}
    assert by_key.get(("target_list", "milestones")) == "reviewed_correct"
    assert ("session_end", "milestones") not in by_key
    assert by_key.get(("session_fork", "milestones")) == "reviewed_correct"


def test_reviewed_correct_advice_is_evidence_not_routing_hint():
    for c in chk.find_collection_coupling():
        if c["status"] == "reviewed_correct":
            assert "iter_target_records" not in c["advice"] or "NOT" in c["advice"]
            assert c["advice"] == cl.REVIEWED_LEGITIMATE_COLLECTION_READS[
                (c["verb"], c["collection"])]


def test_operations_is_not_a_profession_collection():
    assert "operations" not in cl.PROFESSION_CONCRETE_COLLECTIONS
    assert "milestones" in cl.PROFESSION_CONCRETE_COLLECTIONS
    assert "opportunities" in cl.PROFESSION_CONCRETE_COLLECTIONS


_SYNTH_COLLECTION_NEW = '''
def load_project():
    return {}
def cmd_doc_synthetic_coll():
    # doc_* is L2 (shared); reading a dev collection directly is a NEW coupling.
    data = load_project()
    for m in data["milestones"]:
        pass
    also = data.get("opportunities", [])
'''

_SYNTH_COLLECTION_VIA_HELPER = '''
def _synth_walk(data):
    return list(data.get("milestones", []))
def cmd_status_synthetic_coll():
    # status is L2; the read lives in a helper → attributed transitively.
    data = {}
    _synth_walk(data)
'''

_SYNTH_COLLECTION_L3_OK = '''
def cmd_pr_synthetic_coll():
    # pr_* is L3 (dev profession default) — reading data['milestones'] from a
    # dev-specific handler is legit, not a coupling violation. (milestone_* moved
    # to L2 in e-5061 step 2, so it is no longer a valid L3 example.)
    data = {}
    for m in data["milestones"]:
        pass
'''

_SYNTH_COLLECTION_OPERATIONS_OK = '''
def cmd_doc_synthetic_ops():
    # operations is L1 cross-profession, not a profession concrete → not flagged.
    data = {}
    for o in data.get("operations", []):
        pass
'''


def test_checker_flags_new_collection_read_direct(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_COLLECTION_NEW)
    hits = chk.find_collection_coupling(path)
    cols = sorted((h["verb"], h["collection"]) for h in hits)
    assert cols == [("doc_synthetic_coll", "milestones"),
                    ("doc_synthetic_coll", "opportunities")], hits
    assert all(h["status"] == "new_violation" for h in hits)


def test_checker_flags_collection_read_via_helper(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_COLLECTION_VIA_HELPER)
    hits = chk.find_collection_coupling(path)
    assert len(hits) == 1, hits
    assert hits[0]["verb"] == "status_synthetic_coll"
    assert hits[0]["collection"] == "milestones"
    assert hits[0]["via"] == "_synth_walk"


def test_checker_ignores_l3_collection_read(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_COLLECTION_L3_OK)
    assert chk.find_collection_coupling(path) == []


def test_checker_ignores_operations_collection(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_COLLECTION_OPERATIONS_OK)
    assert chk.find_collection_coupling(path) == []


_SYNTH_COLLECTION_WRITE_CTX = '''
def cmd_doc_synthetic_write():
    # A shared (doc→L2) handler that WRITES a same-named local dict key is NOT a
    # reach into project data — must not be a false positive (maintainability
    # review 2026-08-03: only ast.Load subscripts count).
    result = {}
    result["milestones"] = []
    result["opportunities"] = compute()
    del result["accounts"]
'''


def test_checker_ignores_collection_write_context(tmp_path):
    path = _write(tmp_path, "commands.py", _SYNTH_COLLECTION_WRITE_CTX)
    assert chk.find_collection_coupling(path) == []


def test_governing_verbs_attribution_crosses_module_boundary():
    tree_a = ast.parse("def _synth_xwalk(d):\n    return d.get('milestones')\n")
    funcs_a = chk._build_function_index(tree_a)
    tree_b = ast.parse("def cmd_doc_synthxmod():\n    _synth_xwalk({})\n")
    funcs_b = chk._build_function_index(tree_b)
    trees = [("a.py", tree_a, funcs_a), ("b.py", tree_b, funcs_b)]

    gov = chk._governing_shared_verbs(trees, funcs_a, 2)
    assert {v for v, _s, _via in gov} == {"doc_synthxmod"}, gov
    assert all(via == "_synth_xwalk" for _v, _s, via in gov), gov

    gov_single = chk._governing_shared_verbs([("a.py", tree_a, funcs_a)], funcs_a, 2)
    assert gov_single == [], gov_single


def test_governing_verbs_attribution_is_transitive_helper_to_helper():
    tree_a = ast.parse(
        "def _synth_deep(d):\n"
        "    return d.get('milestones')\n"
        "def _synth_mid(d):\n"
        "    return _synth_deep(d)\n")
    funcs_a = chk._build_function_index(tree_a)
    tree_b = ast.parse("def cmd_doc_synthxdeep():\n    _synth_mid({})\n")
    funcs_b = chk._build_function_index(tree_b)
    trees = [("a.py", tree_a, funcs_a), ("b.py", tree_b, funcs_b)]

    gov = chk._governing_shared_verbs(trees, funcs_a, 2)
    assert {v for v, _s, _via in gov} == {"doc_synthxdeep"}, gov
    assert all(via == "_synth_deep" for _v, _s, via in gov), gov

    cmap = chk._build_reverse_call_graph(trees)
    assert chk._cmd_handlers_reaching(cmap, "_synth_deep") == ["cmd_doc_synthxdeep"]


def test_reverse_call_graph_is_cycle_guarded():
    tree = ast.parse(
        "def _synth_a(d):\n    return _synth_b(d)\n"
        "def _synth_b(d):\n    return _synth_a(d)\n"
        "def cmd_doc_synthxcycle():\n    _synth_a({})\n")
    funcs = chk._build_function_index(tree)
    trees = [("m.py", tree, funcs)]
    cmap = chk._build_reverse_call_graph(trees)
    assert chk._cmd_handlers_reaching(cmap, "_synth_b") == ["cmd_doc_synthxcycle"]


def test_scanned_paths_default_includes_family_modules_and_shared():
    default = chk._scanned_paths()
    bases = {os.path.basename(p) for p in default}
    assert "commands.py" in bases
    assert "commands_shared.py" in bases
    assert chk._scanned_paths("/tmp/fixture_commands.py") == ["/tmp/fixture_commands.py"]


def test_propose_clean_ledger_has_no_gaps():
    p = cl.propose()
    assert p["ok"] is True
    assert p["gap_count"] == 0
    assert p["proposals"] == []
    assert set(p["scope_menu"]) == set(cl.SCOPE_LEVELS)
    assert set(p["owner_menu"]) == cl.PROFESSIONS


def test_propose_unknown_noun_verb_is_a_low_confidence_scope_gap():
    p = cl.propose(live={"payroll_run"}, skills_dir="/nonexistent")
    assert p["ok"] is False and p["gap_count"] == 1
    gap = p["proposals"][0]
    assert gap["kind"] == "verb" and gap["gap"] == "scope"
    assert gap["noun"] == "payroll"
    assert gap["proposed_scope"] == "" and gap["confidence"] == "low"
    edit = gap["edits"][0]
    assert edit["dict"] == "_NOUN_SCOPE" and edit["key"] == "payroll"


def test_propose_profession_token_verb_is_high_confidence_l3():
    p = cl.propose(live={"backoffice_report"}, skills_dir="/nonexistent")
    gap = p["proposals"][0]
    assert gap["proposed_scope"] == "L3"
    assert gap["proposed_owner"] == "backoffice"
    assert gap["confidence"] == "high"
    assert "_L3_NOUN_PROFESSION" in gap["edits"][0]["note"]


def test_propose_skill_profession_token_is_l3_owned(tmp_path):
    d = tmp_path / "skills"
    d.mkdir()
    (d / "beacon-backoffice-payroll.md").write_text("x", encoding="utf-8")
    p = cl.propose(live=set(), skills_dir=str(d))
    gap = next(g for g in p["proposals"] if g["kind"] == "skill")
    assert gap["gap"] == "scope"
    assert gap["proposed_scope"] == "L3" and gap["proposed_owner"] == "backoffice"
    assert gap["edits"][0]["dict"] == "_SKILL_SCOPE"


def test_propose_is_read_only():
    before = dict(cl._NOUN_SCOPE)
    cl.propose(live={"payroll_run", "backoffice_report"}, skills_dir="/nonexistent")
    assert cl._NOUN_SCOPE == before


def test_scope_classify_skill_is_l4_owned_by_beacon():
    assert cl.skill_scope_of("beacon-scope-classify") == "L4"
    assert cl.skill_owner_of("beacon-scope-classify") == "beacon"


def test_skill_owner_of_dispatches_l3_profession_and_l4_project():
    assert cl.skill_owner_of("beacon-task") == "dev"
    assert cl.skill_owner_of("beacon-sales-email") == "sales"
    assert cl.skill_owner_of("beacon-scope-classify") == "beacon"
    assert cl.skill_owner_of("beacon-map") == ""


def test_l4_skill_is_owned_not_flagged_unowned():
    rec = cl.reconcile_skills_ownership()
    assert "beacon-scope-classify" not in rec["unowned"]
    assert rec["by_owner"].get("beacon") == 1


def test_propose_verb_owner_gap(monkeypatch):
    monkeypatch.setitem(cl._NOUN_SCOPE, "synthledger", "L3")
    p = cl.propose(live={"synthledger_add"}, skills_dir="/nonexistent")
    gap = next(g for g in p["proposals"] if g["capability"] == "synthledger_add")
    assert gap["gap"] == "owner" and gap["kind"] == "verb"
    assert gap["known_scope"] == "L3" and gap["proposed_scope"] == "L3"
    assert gap["edits"][0]["dict"] == "_L3_NOUN_PROFESSION"
    assert gap["edits"][0]["key"] == "synthledger"


def test_propose_skill_owner_gap(monkeypatch, tmp_path):
    d = tmp_path / "skills"
    d.mkdir()
    (d / "beacon-synthledger.md").write_text("x", encoding="utf-8")
    monkeypatch.setitem(cl._SKILL_SCOPE, "beacon-synthledger", "L3")
    p = cl.propose(live=set(), skills_dir=str(d))
    gap = next(g for g in p["proposals"] if g["capability"] == "beacon-synthledger")
    assert gap["gap"] == "owner" and gap["kind"] == "skill"
    assert gap["known_scope"] == "L3"
    assert gap["confidence"] == "low"
    assert gap["edits"][0]["dict"] == "_SKILL_OWNER"


def test_propose_reports_scanned_counts():
    p = cl.propose(live={"payroll_run"}, skills_dir="/nonexistent")
    assert p["scanned"]["verbs"] == 1
    assert p["scanned"]["skills"] == 0


def test_render_proposal_renders_gap(capsys):
    prop = cl.propose(live={"payroll_run"}, skills_dir="/nonexistent")
    chk.render_proposal(prop)
    out = capsys.readouterr().out
    assert "payroll_run" in out
    assert "scope gap" in out
    assert "_NOUN_SCOPE" in out


def test_render_proposal_ok_shows_scanned(capsys):
    chk.render_proposal({"ok": True, "gap_count": 0, "proposals": [],
                         "scope_menu": {}, "owner_menu": [],
                         "scanned": {"verbs": 305, "skills": 57}})
    out = capsys.readouterr().out
    assert "no open gaps" in out
    assert "305 verbs" in out and "57 skills" in out


def test_ratchet_family_tables_agree():
    assert set(chk._RATCHET_SCAN) == set(cl.RATCHET_FAMILIES), (
        "ratchet family tables drifted — cl.RATCHET_FAMILIES and chk._RATCHET_SCAN "
        "must declare the same families: "
        f"lib-only={set(cl.RATCHET_FAMILIES) - set(chk._RATCHET_SCAN)}, "
        f"scanner-only={set(chk._RATCHET_SCAN) - set(cl.RATCHET_FAMILIES)}")


def test_classify_reach_rejects_unknown_family():
    import pytest as _pytest
    with _pytest.raises(ValueError) as exc:
        cl.classify_reach("nonesuch", ("v", "t"))
    assert "nonesuch" in str(exc.value) and "collection" in str(exc.value)
