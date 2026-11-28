"""Auth configuration errors must not silently disable access control."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from agent_server.config import graph_config
from agent_server.config.graph_config import ConfigError, _resolve_config_path, load_auth_config


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(graph_config.settings.app, "GRAPHS_CONFIG", "")
    return tmp_path


def _write_config(project: Path, data: Any, name: str = "langgraph.json") -> None:
    (project / name).write_text(json.dumps(data))


class TestResolveConfigPath:
    @pytest.mark.parametrize("name", ["prod.json", "./langgraph.json", "langgraph.json"])
    def test_missing_named_config_refuses_discovery(
        self, project: Path, monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        _write_config(project, {"graphs": {}}, name="aegra.json")
        if name == "prod.json":
            _write_config(project, {"graphs": {}})
        monkeypatch.setattr(graph_config.settings.app, "GRAPHS_CONFIG", name)

        with pytest.raises(ConfigError, match="GRAPHS_CONFIG"):
            _resolve_config_path()

    def test_existing_named_config_wins(self, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _write_config(project, {"graphs": {}})
        _write_config(project, {"graphs": {}}, name="prod.json")
        monkeypatch.setattr(graph_config.settings.app, "GRAPHS_CONFIG", "prod.json")

        assert _resolve_config_path() == Path("prod.json")

    @pytest.mark.parametrize("value", [None, ""])
    def test_unset_env_discovers_only_langgraph_json(
        self, project: Path, monkeypatch: pytest.MonkeyPatch, value: str | None
    ) -> None:
        _write_config(project, {"graphs": {}}, name="aegra.json")
        monkeypatch.setattr(graph_config.settings.app, "GRAPHS_CONFIG", value)
        assert _resolve_config_path() is None

        _write_config(project, {"graphs": {}})
        assert _resolve_config_path() == Path("langgraph.json")


class TestLoadAuthConfig:
    def test_returns_valid_auth(self, project: Path) -> None:
        auth = {"path": "./auth.py:auth", "disable_studio_auth": True}
        _write_config(project, {"auth": auth})
        assert load_auth_config() == auth

    @pytest.mark.parametrize("config", [{}, {"auth": None}, {"auth": {}}])
    def test_absent_or_empty_auth_means_no_auth(self, project: Path, config: dict) -> None:
        _write_config(project, config)
        assert load_auth_config() is None

    @pytest.mark.parametrize("auth", ["./auth.py:auth", ["./auth.py:auth"], [], True, False, 1, 0, ""])
    def test_non_object_auth_refuses(self, project: Path, auth: Any) -> None:
        _write_config(project, {"auth": auth})
        with pytest.raises(ConfigError, match="'auth' must be an object"):
            load_auth_config()

    @pytest.mark.parametrize("key", ["paht", "Path", "auth_path"])
    def test_unknown_auth_key_refuses(self, project: Path, key: str) -> None:
        _write_config(project, {"auth": {key: "./auth.py:auth"}})
        with pytest.raises(ConfigError, match="Unknown key"):
            load_auth_config()

    @pytest.mark.parametrize("path", [None, 1, ["./auth.py:auth"]])
    def test_non_string_path_refuses(self, project: Path, path: Any) -> None:
        _write_config(project, {"auth": {"path": path}})
        with pytest.raises(ConfigError, match="must be a string"):
            load_auth_config()

    def test_langgraph_only_keys_are_accepted_with_warning(self, project: Path) -> None:
        auth = {"path": "./auth.py:auth", "openapi": {"securitySchemes": {}}, "cache": {"ttl_seconds": 60}}
        _write_config(project, {"auth": auth})
        with patch.object(graph_config.logger, "warning") as warning:
            assert load_auth_config() == auth
        warning.assert_called_once()
        assert "have no effect" in warning.call_args.args[0]
