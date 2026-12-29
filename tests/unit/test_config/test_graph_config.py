"""Unit tests for HTTP and store configuration loading"""

import json
from pathlib import Path

import pytest

from agent_server.config import graph_config as graph_config_module
from agent_server.config.graph_config import (
    get_extensions,
    load_checkpointer_config,
    load_http_config,
    load_store_config,
    parse_graph_entry,
)
from agent_server.config.settings import settings


@pytest.fixture(autouse=True)
def discover_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """These loader tests exercise discovery, not an explicitly named config."""
    monkeypatch.setattr(settings.app, "GRAPHS_CONFIG", "")


def test_load_http_config_from_langgraph_json(tmp_path, monkeypatch):
    """Test loading HTTP config from langgraph.json in the CWD"""
    # Change to temp directory
    monkeypatch.chdir(tmp_path)

    # Create langgraph.json with http config
    config_file = tmp_path / "langgraph.json"
    config_file.write_text(
        json.dumps(
            {
                "graphs": {"test": "./test.py:graph"},
                "http": {
                    "app": "./custom.py:app",
                    "enable_custom_route_auth": True,
                },
            }
        )
    )

    config = load_http_config()

    assert config is not None
    assert config["app"] == "./custom.py:app"
    assert config["enable_custom_route_auth"] is True


def test_load_http_config_prefers_graphs_config_env(tmp_path, monkeypatch):
    """Test that the GRAPHS_CONFIG env var takes precedence over ./langgraph.json"""
    monkeypatch.chdir(tmp_path)

    env_config = tmp_path / "custom.langgraph.json"
    env_config.write_text(
        json.dumps(
            {
                "graphs": {"test": "./test.py:graph"},
                "http": {"app": "./env_custom.py:app"},
            }
        )
    )

    cwd_config = tmp_path / "langgraph.json"
    cwd_config.write_text(
        json.dumps(
            {
                "graphs": {"test": "./test.py:graph"},
                "http": {"app": "./cwd_custom.py:app"},
            }
        )
    )

    monkeypatch.setattr(settings.app, "GRAPHS_CONFIG", str(env_config))

    config = load_http_config()

    assert config is not None
    assert config["app"] == "./env_custom.py:app"


def test_load_http_config_no_config(tmp_path, monkeypatch):
    """Test loading when no config file exists"""
    # Change to temp directory
    monkeypatch.chdir(tmp_path)

    config = load_http_config()

    assert config is None


def test_load_http_config_no_http_section(tmp_path, monkeypatch):
    """Test loading when config exists but no http section"""
    # Change to temp directory
    monkeypatch.chdir(tmp_path)

    config_file = tmp_path / "langgraph.json"
    config_file.write_text(json.dumps({"graphs": {"test": "./test.py:graph"}}))

    config = load_http_config()

    assert config is None


def test_load_http_config_invalid_json(tmp_path, monkeypatch):
    """Test loading when config file has invalid JSON"""
    # Change to temp directory
    monkeypatch.chdir(tmp_path)

    config_file = tmp_path / "langgraph.json"
    config_file.write_text("{ invalid json }")

    # Should return None and log warning
    config = load_http_config()

    assert config is None


# ============================================================================
# Store Config Tests
# ============================================================================


def test_load_store_config_with_index(tmp_path, monkeypatch):
    """Test loading store config with index configuration"""
    monkeypatch.chdir(tmp_path)

    config_file = tmp_path / "langgraph.json"
    config_file.write_text(
        json.dumps(
            {
                "graphs": {"test": "./test.py:graph"},
                "store": {
                    "index": {
                        "dims": 1536,
                        "embed": "openai:text-embedding-3-small",
                    }
                },
            }
        )
    )

    config = load_store_config()

    assert config is not None
    assert config["index"]["dims"] == 1536
    assert config["index"]["embed"] == "openai:text-embedding-3-small"


def test_load_store_config_no_config(tmp_path, monkeypatch):
    """Test loading when no config file exists"""
    monkeypatch.chdir(tmp_path)

    config = load_store_config()

    assert config is None


def test_load_store_config_no_store_section(tmp_path, monkeypatch):
    """Test loading when config exists but no store section"""
    monkeypatch.chdir(tmp_path)

    config_file = tmp_path / "langgraph.json"
    config_file.write_text(json.dumps({"graphs": {"test": "./test.py:graph"}}))

    config = load_store_config()

    assert config is None


# ============================================================================
# Checkpointer Config Tests
# ============================================================================


def test_load_checkpointer_config_with_ttl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test loading checkpointer config with a ttl block"""
    monkeypatch.chdir(tmp_path)

    config_file = tmp_path / "langgraph.json"
    config_file.write_text(
        json.dumps(
            {
                "graphs": {"test": "./test.py:graph"},
                "checkpointer": {"ttl": {"strategy": "delete", "default_ttl": 43200}},
            }
        )
    )

    config = load_checkpointer_config()

    assert config is not None
    assert config["ttl"]["strategy"] == "delete"
    assert config["ttl"]["default_ttl"] == 43200


def test_load_checkpointer_config_no_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test loading when config exists but has no checkpointer section"""
    monkeypatch.chdir(tmp_path)

    config_file = tmp_path / "langgraph.json"
    config_file.write_text(json.dumps({"graphs": {"test": "./test.py:graph"}}))

    config = load_checkpointer_config()

    assert config is None


def test_load_checkpointer_config_no_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test loading when no config file exists"""
    monkeypatch.chdir(tmp_path)

    config = load_checkpointer_config()

    assert config is None


class TestGraphEntryParsing:
    """The graphs section accepts a string or an object with path/description."""

    def test_string_form(self) -> None:
        entry = parse_graph_entry("agent", "./graphs/agent.py:graph")

        assert entry == {"file_path": "./graphs/agent.py", "export_name": "graph"}

    def test_object_form_with_description(self) -> None:
        entry = parse_graph_entry("agent", {"path": "./graphs/agent.py:graph", "description": "ReAct agent"})

        assert entry == {
            "file_path": "./graphs/agent.py",
            "export_name": "graph",
            "description": "ReAct agent",
        }

    def test_null_description_is_absent(self) -> None:
        entry = parse_graph_entry("agent", {"path": "./graphs/agent.py:graph", "description": None})

        assert "description" not in entry

    @pytest.mark.parametrize(
        ("raw", "message"),
        [
            ({"description": "Missing path"}, "missing required 'path'"),
            ({"path": 42}, "field 'path' must be a string"),
            ({"path": "./agent.py:graph", "description": 42}, "field 'description' must be a string"),
            (42, "configuration must be a string or object"),
            ({"path": "./agent.py"}, "Invalid graph path format"),
            ({"path": ":graph"}, "Invalid graph path format"),
            ({"path": "./agent.py:"}, "Invalid graph path format"),
        ],
    )
    def test_invalid_entries_fail_loudly(self, raw: object, message: str) -> None:
        with pytest.raises(ValueError, match=message):
            parse_graph_entry("broken", raw)


@pytest.fixture
def logged_warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Warnings the config module logs; structlog output does not reach caplog."""
    recorded: list[str] = []
    monkeypatch.setattr(graph_config_module.logger, "warning", lambda event, *args, **kwargs: recorded.append(event))
    return recorded


def test_get_extensions_returns_empty_dict_when_no_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    assert get_extensions() == {}


def test_get_extensions_returns_empty_dict_when_section_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, logged_warnings: list[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "langgraph.json").write_text(json.dumps({"graphs": {"agent": "./graph.py:graph"}}))

    assert get_extensions() == {}
    assert logged_warnings == []


def test_get_extensions_returns_dict_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, logged_warnings: list[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    contents = {"feature": True, "nested": {"list": [1, {"x": None}]}}
    (tmp_path / "langgraph.json").write_text(json.dumps({"graphs": {}, "extensions": contents}))

    assert get_extensions() == contents
    assert logged_warnings == []


@pytest.mark.parametrize("value", [None, ["a", "b"], "my_app", 42, True])
def test_get_extensions_warns_and_returns_empty_dict_when_section_not_an_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, logged_warnings: list[str], value: object
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "langgraph.json").write_text(json.dumps({"extensions": value}))

    assert get_extensions() == {}
    assert len(logged_warnings) == 1
    assert "not a JSON object" in logged_warnings[0]
