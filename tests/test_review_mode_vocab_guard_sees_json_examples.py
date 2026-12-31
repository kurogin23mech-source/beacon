import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUARD = ROOT / "scripts" / "check-review-mode-vocab.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("review_mode_vocab", GUARD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_SCHEMA_EXAMPLE = '''## 出力 (JSON)

```json
{
  "mode": "%s",
  "target": "PR #1"
}
```
'''


def test_json_schema_example_is_not_a_blind_spot():
    mod = _load_guard()
    path = ROOT / "skills" / "maintainability-review" / "SKILL.md"
    declared = mod._declared_modes(str(path))
    assert declared, "出力スキーマ例から mode 名が 1 つも採れていない (死角が再発)"
    assert declared <= set(mod.review_spine.ARTIFACT_MODES), (
        f"正本が kernel に無い mode を名乗っている: "
        f"{sorted(declared - set(mod.review_spine.ARTIFACT_MODES))}")


def test_guard_goes_red_when_json_example_names_an_unknown_mode(tmp_path):
    mod = _load_guard()
    kernel = set(mod.review_spine.ARTIFACT_MODES)
    assert "full" not in kernel, (
        "前提が崩れた: kernel が 'full' を持つなら、この試験が測る反転が成立しない")

    seeded = tmp_path / "SKILL.md"
    seeded.write_text(_SCHEMA_EXAMPLE % "diff | full", encoding="utf-8")

    declared = mod._declared_modes(str(seeded))
    assert "full" in declared, (
        "JSON 例の 'full' を抽出できていない —— これが初版の偽の緑そのもの。"
        f"抽出結果: {sorted(declared)}")
    assert declared - kernel == {"full"}, (
        f"未知語の集合が 'full' だけでない (抽出が粗い): {sorted(declared - kernel)}")


def test_guard_main_exits_nonzero_when_an_instrument_drifts(tmp_path, monkeypatch):
    mod = _load_guard()
    skills = tmp_path / "skills"
    for name in mod.INSTRUMENTS:
        d = skills / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            _SCHEMA_EXAMPLE % "diff | whole-target", encoding="utf-8")
    (skills / mod.INSTRUMENTS[0] / "SKILL.md").write_text(
        _SCHEMA_EXAMPLE % "diff | full", encoding="utf-8")

    monkeypatch.setattr(mod, "ROOT", str(tmp_path))
    assert mod.main() == 1, "instrument がドリフトしているのに main が 0 を返した"


def test_guard_main_is_green_when_no_instrument_drifts(tmp_path, monkeypatch):
    mod = _load_guard()
    explanatory = "bundle の mode の値をそのまま (diff / whole-target / full-surface / decision-audit)"
    skills = tmp_path / "skills"
    for name in mod.INSTRUMENTS:
        d = skills / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            _SCHEMA_EXAMPLE % explanatory, encoding="utf-8")

    monkeypatch.setattr(mod, "ROOT", str(tmp_path))
    assert mod.main() == 0, (
        "説明形の mode 行で偽の赤が出た (抽出が説明文から非 mode 語を拾っている)")

    declared = mod._declared_modes(
        str(skills / mod.INSTRUMENTS[0] / "SKILL.md"))
    assert "bundle" not in declared, (
        f"説明文の 'bundle' を mode として拾っている: {sorted(declared)}")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
