from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import routers_projects as rp
import sales_entities


def _funnelless_sales():
    return {
        "profession": "sales",
        "opportunities": [{"id": "opp-3", "phase": "先方検討中"}],
        "milestones": [],
    }


def test_slim_enrich_resolves_default_opportunity_funnel():
    data = _funnelless_sales()
    enriched = rp._enrich_project_slim(data)
    names = [p.get("name") for p in enriched["opportunity_phases"]]
    seed_names = [p["name"] for p in sales_entities.DEFAULT_OPPORTUNITY_PHASES]
    assert names == seed_names
    assert enriched["account_phases"] and enriched["prospect_phases"]


def test_full_enrich_resolves_default_opportunity_funnel():
    enriched = rp._enrich_project(_funnelless_sales())
    assert len(enriched["opportunity_phases"]) > 0


def test_enrich_does_not_mutate_source():
    data = _funnelless_sales()
    rp._enrich_project_slim(data)
    assert "opportunity_phases" not in data


def test_configured_funnel_passes_through_unchanged():
    custom = [{"name": "独自A"}, {"name": "独自B"}]
    data = {"profession": "sales", "opportunity_phases": custom,
            "opportunities": [], "milestones": []}
    enriched = rp._enrich_project_slim(data)
    assert [p["name"] for p in enriched["opportunity_phases"]] == ["独自A", "独自B"]


def test_non_sales_is_a_noop():
    enriched = rp._enrich_project_slim({"profession": "dev", "milestones": []})
    assert "opportunity_phases" not in enriched


def test_profession_variants_are_treated_as_sales():
    for prof in ("Sales", " sales ", "SALES"):
        enriched = rp._enrich_project_slim({"profession": prof,
                                            "opportunities": [], "milestones": []})
        assert enriched["opportunity_phases"], f"funnel dropped for profession={prof!r}"


def test_payload_funnels_is_the_single_source():
    dev = sales_entities.payload_funnels({"profession": "dev"})
    assert dev == {}
    sales = sales_entities.payload_funnels({"profession": "sales", "opportunities": []})
    assert set(sales) == {"opportunity_phases", "account_phases", "prospect_phases"}
