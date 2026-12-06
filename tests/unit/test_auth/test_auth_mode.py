"""Auth mode follows the loaded module, not AUTH_TYPE alone."""

from unittest.mock import patch

import pytest
from langgraph_sdk import Auth

from agent_server.auth import middleware


@pytest.mark.parametrize("has_module", [False, True])
def test_noop_type_still_detects_a_configured_auth_module(has_module: bool) -> None:
    auth = Auth() if has_module else None
    with (
        patch.object(middleware.settings.app, "AUTH_TYPE", "noop"),
        patch.object(middleware.LangGraphAuthBackend, "_load_auth_instance", return_value=auth),
    ):
        assert middleware.auth_module_configured() is has_module
