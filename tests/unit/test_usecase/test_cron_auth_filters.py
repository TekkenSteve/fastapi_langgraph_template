"""Cron authorization filters must constrain SQL, not merely reach the service."""

from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from agent_server.domain.crons import CronCountRequest, CronSearchRequest
from agent_server.usecase.cron.service import CronService


@pytest.mark.parametrize("operation", ["search", "count", "delete"])
async def test_cron_queries_apply_auth_filter_and_tenant_scope(operation: str) -> None:
    session = AsyncMock()
    session.scalar.return_value = None
    session.scalars.return_value = Mock()
    session.scalars.return_value.all.return_value = []
    service = CronService(session)
    filters = {"team": "blue"}

    if operation == "search":
        await service.search_crons(CronSearchRequest(metadata={"env": "prod"}), "alice", filters=filters)
        stmt = session.scalars.await_args.args[0]
    elif operation == "count":
        await service.count_crons(CronCountRequest(metadata={"env": "prod"}), "alice", filters=filters)
        stmt = session.scalar.await_args.args[0]
    else:
        with pytest.raises(HTTPException) as error:
            await service.delete_cron("cron-1", "alice", filters=filters)
        assert error.value.status_code == 404
        session.delete.assert_not_awaited()
        session.commit.assert_not_awaited()
        stmt = session.scalar.await_args.args[0]

    compiled = stmt.compile(dialect=postgresql.dialect())
    params = list(compiled.params.values())
    assert "crons.user_id =" in str(compiled)
    assert "alice" in params
    assert {"team": "blue"} in params
    assert "@>" in str(compiled)
    if operation != "delete":
        assert {"env": "prod"} in params
    else:
        assert "cron-1" in params
        assert "FOR UPDATE" in str(compiled)
