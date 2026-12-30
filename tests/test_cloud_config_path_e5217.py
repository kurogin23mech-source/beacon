from __future__ import annotations


def test_fake_cloud_config_resolves_in_every_namespace(fake_cloud_config):
    import commands
    import cmd_trigger
    import commands_shared
    expected = str(fake_cloud_config / "cloud.json")
    assert commands._get_cloud_config_path() == expected
    assert cmd_trigger._get_cloud_config_path() == expected
    assert commands_shared._get_cloud_config_path() == expected


def test_seam_is_the_env_var_not_the_symbol(fake_cloud_config, monkeypatch):
    import commands
    import cmd_trigger
    other = fake_cloud_config.parent / "elsewhere" / ".beacon"
    other.mkdir(parents=True)
    (other / "project.json").write_text("{}")
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(other / "project.json"))
    expected = str(other / "cloud.json")
    assert commands._get_cloud_config_path() == expected
    assert cmd_trigger._get_cloud_config_path() == expected
