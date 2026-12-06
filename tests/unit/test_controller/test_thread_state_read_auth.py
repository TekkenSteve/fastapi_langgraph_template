"""POST /threads/{id}/state with no update is a read, so the threads.read filter must apply."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from agent_server.controller.http.routers.threads import update_thread_state
from agent_server.domain import ThreadStateUpdate, User

USER = User(identity="alice", scopes=[])


@pytest.mark.asyncio
async def test_read_via_post_applies_the_threads_read_filter() -> None:
    handle = AsyncMock(return_value={"team": "blue"})
    visible = AsyncMock()
    get_state = AsyncMock(return_value="state")

    with (
        patch("agent_server.controller.http.routers.threads.handle_event", handle),
        patch("agent_server.controller.http.routers.threads.ensure_thread_visible", visible),
        patch("agent_server.controller.http.routers.threads.get_thread_state", get_state),
    ):
        result = await update_thread_state("t-1", ThreadStateUpdate(subgraphs=True), user=USER)

    assert result == "state"
    ctx, value = handle.await_args.args
    assert (ctx.resource, ctx.action) == ("threads", "read")
    assert value == {"thread_id": "t-1"}
    visible.assert_awaited_once_with("t-1", USER, {"team": "blue"})
    get_state.assert_awaited_once()


@pytest.mark.asyncio
async def test_read_via_post_of_a_hidden_thread_returns_no_state() -> None:
    get_state = AsyncMock()

    with (
        patch("agent_server.controller.http.routers.threads.handle_event", AsyncMock(return_value={"team": "blue"})),
        patch(
            "agent_server.controller.http.routers.threads.ensure_thread_visible",
            AsyncMock(side_effect=HTTPException(404)),
        ),
        patch("agent_server.controller.http.routers.threads.get_thread_state", get_state),
        pytest.raises(HTTPException) as exc_info,
    ):
        await update_thread_state("t-1", ThreadStateUpdate(), user=USER)

    assert exc_info.value.status_code == 404
    get_state.assert_not_awaited()


@pytest.mark.asyncio
async def test_state_update_does_not_dispatch_threads_read() -> None:
    handle = AsyncMock()

    with (
        patch("agent_server.controller.http.routers.threads.handle_event", handle),
        patch("agent_server.controller.http.routers.threads._get_thread_graph_id", AsyncMock(return_value=None)),
        pytest.raises(HTTPException) as exc_info,
    ):
        await update_thread_state("t-1", ThreadStateUpdate(values={"a": 1}), user=USER)

    assert exc_info.value.status_code == 400
    handle.assert_not_awaited()
