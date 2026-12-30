import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import code_graph as cg
import code_graph_query as q


def _graph():
    g = cg.CodeGraph()
    g.add_node(cg.Node(id="lib/auth.py", path="lib/auth.py", seam="exec-auth",
                       contract="id_token を発行", guard_test="tests/test_auth.py"))
    g.add_node(cg.Node(id="lib/store.py", path="lib/store.py", seam="exec-auth"))
    g.add_node(cg.Node(id="lib/core.py", path="lib/core.py", seam="phase-cyclic"))
    return g


def test_coverage_reports_navigable_clusters():
    report = q.seam_coverage(_graph(), ["exec-auth", "phase-cyclic"])
    assert report["all_covered"] is True
    assert report["covered_count"] == 2 and report["cluster_count"] == 2
    exec_auth = next(c for c in report["clusters"] if c["cluster"] == "exec-auth")
    assert exec_auth["member_count"] == 2
    assert exec_auth["with_contract"] == 1
    assert exec_auth["with_guard_test"] == 1


def test_coverage_flags_uncovered_migration_cluster():
    report = q.seam_coverage(_graph(), ["exec-auth", "no-such-cluster"])
    assert report["all_covered"] is False
    gap = next(c for c in report["clusters"] if c["cluster"] == "no-such-cluster")
    assert gap["covered"] is False and gap["member_count"] == 0


def test_coverage_accepts_seam_prefixed_names():
    report = q.seam_coverage(_graph(), ["seam:exec-auth"])
    assert report["clusters"][0]["cluster"] == "exec-auth"
    assert report["clusters"][0]["covered"] is True


def test_ledger_axis_parsing():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "graph_migration_coverage",
        os.path.join(os.path.dirname(__file__), "..", "scripts", "graph-migration-coverage.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    content = (
        "---\nformat: table\n---\n# ledger\n\n```beacon-table\n"
        '{"columns":[{"key":"axis","label":"axis","type":"text"}],'
        '"rows":['
        '{"id":"r1","cells":{"axis":"exec-auth"}},'
        '{"id":"r2","cells":{"axis":"phase-cyclic"}},'
        '{"id":"r3","cells":{"axis":"exec-auth"}}]}'
        "\n```\n"
    )
    assert mod.ledger_cluster_axes(content) == ["exec-auth", "phase-cyclic"]
