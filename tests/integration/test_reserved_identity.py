"""Externally authenticated callers cannot impersonate shared assistant ownership."""

from typing import Annotated
from unittest.mock import patch

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from langgraph_sdk import Auth

from agent_server.auth.deps import require_auth
from agent_server.auth.middleware import LangGraphAuthBackend
from agent_server.domain.user import User


@pytest.mark.parametrize("identity, status", [("system", 401), ("alice", 200)])
def test_authentication_rejects_only_reserved_owner_identity(identity: str, status: int) -> None:
    auth = Auth()

    @auth.authenticate
    async def authenticate(headers: dict[str, str]) -> dict[str, str]:
        return {"identity": identity}

    app = FastAPI()

    @app.post("/protected")
    async def protected(user: Annotated[User, Depends(require_auth)]) -> dict[str, str]:
        return {"owner": user.identity}

    with patch.object(LangGraphAuthBackend, "_load_auth_instance", return_value=auth):
        response = TestClient(app).post("/protected")

    assert response.status_code == status
    if status == 401:
        assert "reserved" in response.text
    else:
        assert response.json() == {"owner": identity}
