"""No-auth graph user shorthand is separate from the server authentication identity."""

from unittest.mock import patch

import pytest
from langchain_core.runnables.config import ensure_config

from agent_server.domain.run_config import configurable_user_id, sanitize_client_config, server_owned_config_keys
from agent_server.domain.user import User
from agent_server.repo.graphs.langgraph_service import create_run_config


@pytest.mark.parametrize("auth_configured", [False, True])
def test_client_user_shorthand_depends_on_loaded_auth_module(auth_configured: bool) -> None:
    user = User(identity="anonymous", display_name="Anonymous User", is_authenticated=False)
    client = {
        "user_id": "root-user",
        "configurable": {
            "user_id": "business-user",
            "user_display_name": "Business User",
            "langgraph_auth_user": {"identity": "victim"},
            "langgraph_auth_user_id": "victim",
            "langgraph_auth_permissions": ["admin"],
            "thread_id": "foreign-thread",
        },
    }
    # Run preparation and execution both sanitize the configuration.
    prepared = sanitize_client_config(client, server_owned=server_owned_config_keys(auth_configured=auth_configured))
    with patch("agent_server.repo.graphs.langgraph_service.auth_module_configured", return_value=auth_configured):
        config = create_run_config(
            "run-1", "thread-1", user, assistant_id="assistant-1", graph_id="graph-1", additional_config=prepared
        )

    normalized = ensure_config(config)
    cfg = normalized["configurable"]
    assert cfg["user_id"] == ("anonymous" if auth_configured else "business-user")
    assert cfg["user_display_name"] == ("Anonymous User" if auth_configured else "Business User")
    assert cfg["langgraph_auth_user"] is user
    assert cfg["langgraph_auth_user_id"] == "anonymous"
    assert cfg["langgraph_auth_permissions"] == []
    assert cfg["thread_id"] == "thread-1"
    # Hub skills/MCP must never authorize against the client-selected business identity.
    assert configurable_user_id(config) == "anonymous"


def test_no_auth_without_user_shorthand_defaults_to_server_user() -> None:
    user = User(identity="anonymous", display_name="Anonymous User")
    with patch("agent_server.repo.graphs.langgraph_service.auth_module_configured", return_value=False):
        config = create_run_config("r", "t", user, assistant_id="a", graph_id="g")
    assert config["configurable"]["user_id"] == "anonymous"
    assert config["configurable"]["user_display_name"] == "Anonymous User"
