import importlib.util
import inspect
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
HARNESSES = sorted(p.name for p in SCRIPTS.glob("invert-*.py"))


def _load(name, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name[:-3].replace("-", "_"), SCRIPTS / name)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def _default_file(module):
    return next(v for k, v in vars(module).items() if k in ("APP", "TARGET") and isinstance(v, pathlib.Path))


def _mutations(module):
    for value in list(vars(module).values()):
        if not isinstance(value, (list, tuple)):
            continue
        for row in value:
            if hasattr(row, "edits") or hasattr(row, "old"):
                continue
            if not isinstance(row, tuple):
                continue
            functions = [x for x in row if inspect.isfunction(x)]
            files = [x for x in row if isinstance(x, pathlib.Path)]
            if functions:
                path = files[0] if files else _default_file(module)
                yield row[0], lambda f=functions[0], p=path: f(p.read_text(encoding="utf-8"))
            elif len(row) >= 4 and isinstance(row[1], str) and (ROOT / row[1]).is_file():
                yield row[0], lambda p=row[1], old=row[2]: _found_once(p, old)


def _found_once(path, old):
    assert (ROOT / path).read_text(encoding="utf-8").count(old) == 1


@pytest.mark.parametrize("name", HARNESSES)
def test_every_mutation_still_finds_its_place(name, monkeypatch):
    if "skill-reference" in name or "whole-target" in name:
        pytest.skip("壊し方の持ち方が違う")
    mutations = list(_mutations(_load(name, monkeypatch)))
    assert mutations
    lost = []
    for label, apply in mutations:
        try:
            apply()
        except AssertionError as exc:
            lost.append(f"{label}: {exc}")
    assert lost == []
