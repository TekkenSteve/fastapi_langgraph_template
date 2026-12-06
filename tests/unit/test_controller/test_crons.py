"""Unit tests for cron API helpers."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import HTTPException

from agent_server.controller.http.routers.crons import _authorize_cron_create, _trigger_first_run, update_cron
from agent_server.domain import Run, User
from agent_server.domain.crons import CronCreate, CronUpdate


def _make_cron(
    *,
    assistant_id: str = "agent",
    thread_id: str | None = None,
    on_run_completed: str | None = None,
    payload: dict | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        cron_id="cron-001",
        assistant_id=assistant_id,
        thread_id=thread_id,
        on_run_completed=on_run_completed,
        payload=payload
        if payload is not None
        else {"input": {"messages": [{"role": "user", "content": "hi"}]}, "config": {"k": "v"}},
    )


class TestTriggerFirstRun:
    """Test initial run triggering for cron creation."""

    @pytest.fixture
    def mock_user(self) -> User:
        return User(identity="test-user", scopes=[])

    @pytest.fixture
    def mock_session(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def mock_run(self, mock_user: User) -> Run:
        return Run(
            run_id="run-001",
            thread_id="thread-001",
            assistant_id="agent",
            status="pending",
            input={"messages": [{"role": "user", "content": "hi"}]},
            user_id=mock_user.identity,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

    @pytest.mark.asyncio
    async def test_schedules_cleanup_for_stateless_cron(
        self, mock_user: User, mock_session: AsyncMock, mock_run: Run
    ) -> None:
        cron = _make_cron(thread_id=None, on_run_completed=None)

        with (
            patch("agent_server.controller.http.routers.crons.uuid4", return_value="eph-thread-1"),
            patch(
                "agent_server.controller.http.routers.crons._prepare_run",
                new_callable=AsyncMock,
                return_value=("run-001", mock_run, Mock()),
            ) as mock_prepare,
            patch("agent_server.controller.http.routers.crons.schedule_background_cleanup") as mock_schedule,
        ):
            result = await _trigger_first_run(mock_session, cron, mock_user)

        assert result is mock_run
        mock_prepare.assert_awaited_once()
        assert mock_prepare.await_args.args[1] == "eph-thread-1"
        mock_schedule.assert_called_once_with("run-001", "eph-thread-1", mock_user.identity)

    @pytest.mark.asyncio
    async def test_skips_cleanup_for_thread_bound_cron(
        self, mock_user: User, mock_session: AsyncMock, mock_run: Run
    ) -> None:
        cron = _make_cron(thread_id="thread-bound-1")

        with (
            patch(
                "agent_server.controller.http.routers.crons._prepare_run",
                new_callable=AsyncMock,
                return_value=("run-001", mock_run, Mock()),
            ),
            patch("agent_server.controller.http.routers.crons.schedule_background_cleanup") as mock_schedule,
        ):
            await _trigger_first_run(mock_session, cron, mock_user)

        mock_schedule.assert_not_called()

    @pytest.mark.asyncio
    async def test_skips_cleanup_when_keep_requested(
        self, mock_user: User, mock_session: AsyncMock, mock_run: Run
    ) -> None:
        cron = _make_cron(thread_id=None, on_run_completed="keep")

        with (
            patch("agent_server.controller.http.routers.crons.uuid4", return_value="eph-thread-keep"),
            patch(
                "agent_server.controller.http.routers.crons._prepare_run",
                new_callable=AsyncMock,
                return_value=("run-001", mock_run, Mock()),
            ),
            patch("agent_server.controller.http.routers.crons.schedule_background_cleanup") as mock_schedule,
        ):
            await _trigger_first_run(mock_session, cron, mock_user)

        mock_schedule.assert_not_called()

    @pytest.mark.asyncio
    async def test_deletes_ephemeral_thread_when_initial_run_setup_fails(
        self, mock_user: User, mock_session: AsyncMock
    ) -> None:
        cron = _make_cron(thread_id=None, on_run_completed=None)

        with (
            patch("agent_server.controller.http.routers.crons.uuid4", return_value="eph-thread-fail"),
            patch(
                "agent_server.controller.http.routers.crons._prepare_run",
                new_callable=AsyncMock,
                side_effect=RuntimeError("boom"),
            ),
            patch(
                "agent_server.controller.http.routers.crons.delete_thread_by_id", new_callable=AsyncMock
            ) as mock_delete,
            pytest.raises(RuntimeError, match="boom"),
        ):
            await _trigger_first_run(mock_session, cron, mock_user)

        mock_delete.assert_awaited_once_with("eph-thread-fail", mock_user.identity)


@contextmanager
def _patch_handle_event(**kwargs: Any) -> Iterator[AsyncMock]:
    """One mock for both modules the cron-create chain dispatches from."""
    mock = AsyncMock(**{"return_value": None, **kwargs})
    with (
        patch("agent_server.controller.http.routers.crons.handle_event", mock),
        patch("agent_server.usecase.execution.run_preparation.handle_event", mock),
    ):
        yield mock


class TestAuthorizeCronCreate:
    """Regression tests for the multi-resource auth chain on cron creation.

    Spec contract: cron creation must dispatch ``crons.create`` plus the
    underlying ``assistants.read`` and either ``threads.read`` (thread-bound)
    or ``threads.search`` (stateless). A handler can deny at any layer.
    """

    @pytest.fixture
    def user(self) -> User:
        return User(identity="alice", scopes=[])

    @pytest.fixture
    def request_body(self) -> CronCreate:
        return CronCreate(input={"q": 1}, assistant_id="agent-1", schedule="*/5 * * * *")

    @pytest.mark.asyncio
    async def test_stateless_create_fires_full_chain(self, user: User, request_body: CronCreate) -> None:
        with _patch_handle_event() as mock_handle:
            await _authorize_cron_create(user, request_body, thread_id=None, session=AsyncMock())

        # crons.create, assistants.read, threads.search, then the run the cron fires.
        assert mock_handle.await_count == 4
        contexts = [call.args[0] for call in mock_handle.await_args_list]
        values = [call.args[1] for call in mock_handle.await_args_list]

        assert (contexts[0].resource, contexts[0].action) == ("crons", "create")
        assert (contexts[1].resource, contexts[1].action) == ("assistants", "read")
        assert (contexts[2].resource, contexts[2].action) == ("threads", "search")

        assert (contexts[3].resource, contexts[3].action) == ("threads", "create_run")

        assert values[1] == {"assistant_id": "agent-1"}
        assert values[2] == {}
        assert values[3]["thread_id"] is None

    @pytest.mark.asyncio
    async def test_thread_bound_create_fires_threads_read_instead_of_search(
        self, user: User, request_body: CronCreate
    ) -> None:
        with _patch_handle_event() as mock_handle:
            await _authorize_cron_create(user, request_body, thread_id="t-42", session=AsyncMock())

        assert mock_handle.await_count == 4
        contexts = [call.args[0] for call in mock_handle.await_args_list]
        values = [call.args[1] for call in mock_handle.await_args_list]

        assert (contexts[0].resource, contexts[0].action) == ("crons", "create")
        assert (contexts[1].resource, contexts[1].action) == ("assistants", "read")
        assert (contexts[2].resource, contexts[2].action) == ("threads", "read")

        # Crons.create value carries thread_id; threads.read value targets that thread.
        assert values[0]["thread_id"] == "t-42"
        assert values[2] == {"thread_id": "t-42"}
        assert (contexts[3].resource, contexts[3].action) == ("threads", "create_run")
        assert values[3]["thread_id"] == "t-42"

    @pytest.mark.asyncio
    async def test_chain_stops_when_assistants_read_denies(self, user: User, request_body: CronCreate) -> None:
        """A 403 from assistants.read must short-circuit before threads.read fires."""

        async def fake_handle(ctx, _value: dict[str, object]) -> None:
            if ctx.resource == "assistants":
                raise HTTPException(status_code=403, detail="denied")

        with (
            _patch_handle_event(side_effect=fake_handle) as mock_handle,
            pytest.raises(HTTPException) as exc_info,
        ):
            await _authorize_cron_create(user, request_body, thread_id="t-42", session=AsyncMock())

        assert exc_info.value.status_code == 403
        # Only crons.create and assistants.read should have run.
        assert mock_handle.await_count == 2


class TestAuthorizeCronUpdate:
    """Updates must re-check the same targets as creation, except a disable-only patch."""

    @pytest.mark.parametrize("thread_id", [None, "t-42"])
    @pytest.mark.parametrize(
        "body",
        [{"enabled": True}, {"schedule": "0 1 * * *"}, {"enabled": False, "input": {"q": 2}}],
    )
    async def test_update_fires_full_chain(self, thread_id: str | None, body: dict[str, Any]) -> None:
        user = User(identity="alice")
        cron = _make_cron(thread_id=thread_id)
        cron.enabled = True
        service = AsyncMock()
        service.get_owned_cron.return_value = cron
        session = AsyncMock()
        with (
            _patch_handle_event() as handle,
            patch(
                "agent_server.controller.http.routers.crons.ensure_thread_visible", new_callable=AsyncMock
            ) as visible,
        ):
            await update_cron("cron-001", CronUpdate(**body), user, service, session)

        assert [(call.args[0].resource, call.args[0].action) for call in handle.await_args_list] == [
            ("crons", "update"),
            ("assistants", "read"),
            ("threads", "read" if thread_id else "search"),
            ("threads", "create_run"),
        ]
        if thread_id:
            visible.assert_awaited_once_with(thread_id, user, None, session=session)
        else:
            visible.assert_not_awaited()
        service.update_cron.assert_awaited_once()

    async def test_disable_only_skips_target_checks(self) -> None:
        cron = _make_cron(thread_id="t-42")
        cron.enabled = True
        service = AsyncMock()
        service.get_owned_cron.return_value = cron
        with _patch_handle_event() as handle:
            await update_cron("cron-001", CronUpdate(enabled=False), User(identity="alice"), service, AsyncMock())

        assert [(call.args[0].resource, call.args[0].action) for call in handle.await_args_list] == [
            ("crons", "update")
        ]
        service.update_cron.assert_awaited_once()

    @pytest.mark.parametrize("denied_resource", ["assistants", "threads"])
    async def test_target_denial_stops_update(self, denied_resource: str) -> None:
        cron = _make_cron(thread_id="t-42")
        cron.enabled = True
        service = AsyncMock()
        service.get_owned_cron.return_value = cron

        async def deny(ctx: Any, value: Any) -> None:
            if ctx.resource == denied_resource:
                raise HTTPException(403, "denied")

        with _patch_handle_event(side_effect=deny), pytest.raises(HTTPException) as exc:
            await update_cron("cron-001", CronUpdate(enabled=True), User(identity="alice"), service, AsyncMock())

        assert exc.value.status_code == 403
        service.update_cron.assert_not_awaited()
