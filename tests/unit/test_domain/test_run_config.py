"""Server authority and LangGraph config normalization regression tests."""

from copy import deepcopy
from typing import Any
from unittest.mock import patch

import pytest
from langchain_core.runnables.config import ensure_config

from agent_server.domain.run_config import (
    SERVER_PINNED_CONFIG_KEYS,
    SERVER_PINNED_IDENTITY_KEYS,
    checkpoint_coordinates,
    sanitize_client_config,
)
from agent_server.domain.user import User
from agent_server.repo.graphs.langgraph_service import create_run_config, inject_user_context


def test_normalizes_shorthand_without_mutating_client_config() -> None:
    source = {
        "temperature": 0.1,
        "model": "root",
        "configurable": {"model": "explicit", "nested": {"list": [1]}},
        "tags": ["client"],
        "recursion_limit": 42,
        "metadata": {"custom": True},
    }
    original = deepcopy(source)
    result = sanitize_client_config(source)
    assert result["configurable"] == {"temperature": 0.1, "model": "explicit", "nested": {"list": [1]}}
    assert result["tags"] == ["client"]
    assert result["recursion_limit"] == 42
    result["configurable"]["nested"]["list"].append(2)
    assert source == original


@pytest.mark.parametrize("key", sorted(SERVER_PINNED_CONFIG_KEYS))
def test_drops_reserved_keys_from_every_client_location(key: str) -> None:
    result = sanitize_client_config({key: "victim", "configurable": {key: "victim"}, "metadata": {key: "victim"}})
    assert key not in result
    assert key not in result["configurable"]
    assert key not in result.get("metadata", {})


def test_logs_removed_keys_without_logging_values() -> None:
    with patch("agent_server.domain.run_config.logger.warning") as warning:
        sanitize_client_config({"user_id": "secret-victim", "metadata": {"thread_id": "secret-thread"}})
    assert warning.call_args.kwargs == {"keys": ["metadata.thread_id", "user_id"]}
    assert "secret" not in str(warning.call_args)


def test_drops_internal_keys_and_client_callbacks() -> None:
    result = sanitize_client_config(
        {"__pregel_send": "bad", "configurable": {"__pregel_task_id": "bad"}, "callbacks": [{}]}
    )
    assert result == {"configurable": {}}


@pytest.mark.parametrize("section", ["configurable", "metadata"])
@pytest.mark.parametrize("value", [[], "bad", 0, False])
def test_rejects_non_mapping_sections(section: str, value: Any) -> None:
    with pytest.raises(ValueError, match=f"config.{section}"):
        sanitize_client_config({section: value})


def test_checkpoint_is_coordinates_only() -> None:
    assert checkpoint_coordinates(
        {
            "checkpoint_id": "cp-1",
            "checkpoint_ns": "",
            "checkpoint_map": {"": "cp-1"},
            "thread_id": "victim",
            "user_id": "victim",
            "temperature": 99,
            "__pregel_send": "bad",
        }
    ) == {"checkpoint_id": "cp-1", "checkpoint_ns": "", "checkpoint_map": {"": "cp-1"}}
    assert checkpoint_coordinates({"checkpoint_id": None}) == {}
    assert checkpoint_coordinates(None) == {}


@pytest.mark.parametrize("identity", ["anonymous", "authenticated"])
def test_loaded_auth_pins_identity_even_for_anonymous_named_users(identity: str) -> None:
    user = User(identity=identity, display_name="Server User", permissions=["read"])
    malicious = dict.fromkeys(SERVER_PINNED_CONFIG_KEYS, "victim")
    with (
        patch("agent_server.repo.graphs.langgraph_service.auth_module_configured", return_value=True),
        patch("agent_server.repo.graphs.langgraph_service.get_tracing_callbacks", return_value=[]),
        patch("agent_server.repo.graphs.langgraph_service.get_tracing_metadata", return_value={}),
    ):
        result = create_run_config(
            "run-real",
            "thread-real",
            user,
            assistant_id="assistant-real",
            graph_id="graph-real",
            additional_config={**malicious, "configurable": malicious, "metadata": malicious},
            checkpoint={**malicious, "checkpoint_id": "cp-1", "model": "bad"},
        )
    normalized = ensure_config(result)
    cfg = normalized["configurable"]
    assert cfg["thread_id"] == "thread-real"
    assert cfg["run_id"] == result["run_id"] == "run-real"
    assert cfg["assistant_id"] == "assistant-real"
    assert cfg["graph_id"] == "graph-real"
    assert cfg["user_id"] == cfg["langgraph_auth_user_id"] == identity
    assert cfg["user_display_name"] == "Server User"
    assert cfg["langgraph_auth_user"] is user
    assert cfg["langgraph_auth_permissions"] == ["read"]
    assert cfg["checkpoint_id"] == "cp-1"
    assert "model" not in cfg
    assert "victim" not in normalized["metadata"].values()


def test_checkpoint_coordinates_override_client_config_but_not_server_keys() -> None:
    with (
        patch("agent_server.repo.graphs.langgraph_service.auth_module_configured", return_value=True),
        patch("agent_server.repo.graphs.langgraph_service.get_tracing_callbacks", return_value=[]),
        patch("agent_server.repo.graphs.langgraph_service.get_tracing_metadata", return_value={}),
    ):
        result = create_run_config(
            "r1",
            "t1",
            None,
            assistant_id="a1",
            graph_id="g1",
            additional_config={"configurable": {"checkpoint_id": "old", "model": "client"}},
            checkpoint={"checkpoint_id": "new", "thread_id": "victim", "model": "checkpoint"},
        )
    assert result["configurable"]["checkpoint_id"] == "new"
    assert result["configurable"]["model"] == "client"
    assert result["configurable"]["thread_id"] == "t1"


def test_absent_server_user_cannot_preserve_a_client_identity_or_mutate_source() -> None:
    source = {"configurable": {**dict.fromkeys(SERVER_PINNED_IDENTITY_KEYS, "victim"), "custom": 1}}
    original = deepcopy(source)
    with patch("agent_server.repo.graphs.langgraph_service.auth_module_configured", return_value=True):
        assert inject_user_context(None, source) == {"configurable": {"custom": 1}}
    assert source == original
