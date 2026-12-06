"""Unit tests for run_preparation helpers."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from agent_server.config.graph_config import CheckpointerConfig
from agent_server.domain.runs import RunCreate
from agent_server.domain.user import User
from agent_server.usecase.execution import run_preparation as mod
from agent_server.usecase.execution.run_preparation import (
    _apply_create_run_auth,
    _resolve_checkpoint,
    _resolve_durability,
    _validate_resume_command,
    get_default_durability,
)


@pytest.fixture(autouse=True)
def _fast_settle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Collapse the resume-settle backoff so reject paths don't wait."""
    monkeypatch.setattr(mod, "_RESUME_SETTLE_INTERVAL_SECONDS", 0)


def _thread(status: str) -> SimpleNamespace:
    return SimpleNamespace(status=status)


def _session_returning(thread: object) -> AsyncMock:
    session = AsyncMock()
    session.scalar = AsyncMock(return_value=thread)
    return session


def _patch_fresh_sessions(monkeypatch: pytest.MonkeyPatch, *threads: object) -> None:
    """Make run_preparation's fresh-session poll yield the given threads in order."""
    seq = list(threads)

    async def scalar(_stmt: object) -> object:
        return seq.pop(0) if len(seq) > 1 else (seq[0] if seq else None)

    fresh = AsyncMock()
    fresh.scalar = AsyncMock(side_effect=scalar)
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=fresh)
    ctx.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(mod, "_get_session_maker", lambda: MagicMock(return_value=ctx))


class TestValidateResumeCommand:
    async def test_resume_on_interrupted_thread_passes(self) -> None:
        session = _session_returning(_thread("interrupted"))
        await _validate_resume_command(session, "t1", {"resume": "yes"})

    async def test_resume_none_on_non_interrupted_thread_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """{"resume": None} must still be guarded — None is a valid resume payload."""
        _patch_fresh_sessions(monkeypatch, _thread("idle"))
        session = _session_returning(_thread("idle"))
        with pytest.raises(HTTPException) as exc:
            await _validate_resume_command(session, "t1", {"resume": None})
        assert exc.value.status_code == 400

    async def test_resume_settles_when_status_flips_to_interrupted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The interrupt reaches the client before finalize commits 'interrupted';
        the guard polls a fresh session and accepts once the status settles."""
        _patch_fresh_sessions(monkeypatch, _thread("busy"), _thread("interrupted"))
        session = _session_returning(_thread("busy"))  # first (request-session) read is stale
        await _validate_resume_command(session, "t1", {"resume": "yes"})

    async def test_resume_on_missing_thread_is_404(self) -> None:
        session = _session_returning(None)
        with pytest.raises(HTTPException) as exc:
            await _validate_resume_command(session, "t1", {"resume": None})
        assert exc.value.status_code == 404

    async def test_non_resume_command_skips_check(self) -> None:
        session = _session_returning(_thread("idle"))
        await _validate_resume_command(session, "t1", {"goto": "node"})
        session.scalar.assert_not_awaited()

    async def test_none_command_skips_check(self) -> None:
        session = _session_returning(_thread("idle"))
        await _validate_resume_command(session, "t1", None)
        session.scalar.assert_not_awaited()


class TestUpdateThreadMetadata:
    async def test_rejects_foreign_thread_before_writing(self) -> None:
        session = _session_returning(SimpleNamespace(user_id="other-user"))
        with pytest.raises(HTTPException) as exc:
            await mod.update_thread_metadata(session, "t1", "a1", "g1", user_id="caller")
        assert exc.value.status_code == 404
        session.execute.assert_not_awaited()
        session.add.assert_not_called()

    async def test_update_is_owner_scoped_and_rejects_a_racing_replacement(self) -> None:
        session = _session_returning(SimpleNamespace(user_id="caller"))
        session.execute.return_value = SimpleNamespace(rowcount=0)
        with pytest.raises(HTTPException) as exc:
            await mod.update_thread_metadata(session, "t1", "a1", "g1", user_id="caller")
        assert exc.value.status_code == 404
        stmt = session.execute.await_args.args[0]
        assert "thread.user_id =" in str(stmt)
        assert "caller" in stmt.compile().params.values()

    async def test_updates_owned_thread(self) -> None:
        session = _session_returning(SimpleNamespace(user_id="caller"))
        session.execute.return_value = SimpleNamespace(rowcount=1)
        await mod.update_thread_metadata(session, "t1", "a1", "g1", user_id="caller")
        session.execute.assert_awaited_once()


class TestResolveCheckpoint:
    """The top-level checkpoint_id folds into checkpoint; checkpoint keys win."""

    def test_no_checkpoint_id_returns_checkpoint_unchanged(self) -> None:
        request = SimpleNamespace(checkpoint=None, checkpoint_id=None)
        assert _resolve_checkpoint(request) is None

        request = SimpleNamespace(checkpoint={"checkpoint_ns": "sub"}, checkpoint_id=None)
        assert _resolve_checkpoint(request) == {"checkpoint_ns": "sub"}

    def test_checkpoint_id_folds_into_a_missing_checkpoint(self) -> None:
        request = SimpleNamespace(checkpoint=None, checkpoint_id="0192b5cf-0000-7000-8000-000000000000")
        assert _resolve_checkpoint(request) == {"checkpoint_id": "0192b5cf-0000-7000-8000-000000000000"}

    def test_checkpoint_keys_win_over_the_top_level_id(self) -> None:
        request = SimpleNamespace(
            checkpoint={"checkpoint_id": "from-checkpoint", "checkpoint_ns": "sub"},
            checkpoint_id="0192b5cf-0000-7000-8000-000000000000",
        )
        assert _resolve_checkpoint(request) == {"checkpoint_id": "from-checkpoint", "checkpoint_ns": "sub"}


def _durability_sources(
    monkeypatch: pytest.MonkeyPatch, *, env: str | None, checkpointer: CheckpointerConfig | None
) -> None:
    monkeypatch.setattr(mod.settings.checkpointer, "CHECKPOINT_DURABILITY", env)
    monkeypatch.setattr(mod, "load_checkpointer_config", lambda: checkpointer)


@pytest.fixture
def _fresh_default_durability() -> Iterator[None]:
    get_default_durability.cache_clear()
    yield
    get_default_durability.cache_clear()


@pytest.mark.usefixtures("_fresh_default_durability")
class TestGetDefaultDurability:
    def test_none_when_nothing_is_configured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _durability_sources(monkeypatch, env=None, checkpointer=None)
        assert get_default_durability() is None

    def test_none_when_checkpointer_block_has_no_durability(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _durability_sources(monkeypatch, env=None, checkpointer={"ttl": None})
        assert get_default_durability() is None

    def test_reads_the_langgraph_json_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _durability_sources(monkeypatch, env=None, checkpointer={"durability": "exit"})
        assert get_default_durability() == "exit"

    def test_env_var_wins_over_langgraph_json(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _durability_sources(monkeypatch, env="sync", checkpointer={"durability": "exit"})
        assert get_default_durability() == "sync"

    def test_blank_env_var_falls_through_to_langgraph_json(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _durability_sources(monkeypatch, env="  ", checkpointer={"durability": "async"})
        assert get_default_durability() == "async"

    def test_env_var_is_stripped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _durability_sources(monkeypatch, env=" exit\n", checkpointer=None)
        assert get_default_durability() == "exit"

    @pytest.mark.parametrize("value", ["EXIT", "never", "0"])
    def test_invalid_env_var_raises_naming_the_variable(self, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
        _durability_sources(monkeypatch, env=value, checkpointer=None)
        with pytest.raises(ValueError, match="CHECKPOINT_DURABILITY"):
            get_default_durability()

    @pytest.mark.parametrize("value", ["eventually", True, 1, {"mode": "exit"}])
    def test_invalid_langgraph_json_value_raises_naming_the_key(
        self, monkeypatch: pytest.MonkeyPatch, value: Any
    ) -> None:
        _durability_sources(monkeypatch, env=None, checkpointer=cast(CheckpointerConfig, {"durability": value}))
        with pytest.raises(ValueError, match=r"checkpointer\.durability"):
            get_default_durability()


class TestResolveDurability:
    @pytest.fixture(autouse=True)
    def _server_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mod, "get_default_durability", lambda: "sync")

    def test_run_durability_wins_over_alias_and_server_default(self) -> None:
        request = RunCreate(assistant_id="agent", input={"x": 1}, durability="async", checkpoint_during=False)
        assert _resolve_durability(request) == "async"

    @pytest.mark.parametrize(("checkpoint_during", "expected"), [(True, "async"), (False, "exit")])
    def test_checkpoint_during_maps_like_langgraph(self, checkpoint_during: bool, expected: str) -> None:
        request = RunCreate(assistant_id="agent", input={"x": 1}, checkpoint_during=checkpoint_during)
        assert _resolve_durability(request) == expected

    def test_falls_back_to_server_default(self) -> None:
        assert _resolve_durability(RunCreate(assistant_id="agent", input={"x": 1})) == "sync"

    def test_none_without_run_value_or_server_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mod, "get_default_durability", lambda: None)
        assert _resolve_durability(RunCreate(assistant_id="agent", input={"x": 1})) is None


class TestApplyCreateRunAuth:
    """Unit tests for the threads.create_run auth helper's config/context merge contract."""

    @pytest.fixture
    def mock_user(self) -> User:
        return User(identity="test-user", scopes=[])

    @pytest.mark.asyncio
    async def test_empty_filter_dict_wins_over_value_mutations(self, mock_user: User) -> None:
        """An explicit empty dict {} suppresses in-place value mutations.

        Regression: ``filters if filters`` treated {} as falsy and fell back to
        ``value``, applying in-place mutations despite the handler returning a dict.
        """
        request = RunCreate(assistant_id="a", input={}, config={"original": "kept"})

        def _handler(_ctx: object, value: dict) -> dict:
            value["config"] = {"injected_via_value": True}
            return {}

        with patch(
            "agent_server.usecase.execution.run_preparation.handle_event", new_callable=AsyncMock, side_effect=_handler
        ):
            await _apply_create_run_auth(mock_user, "t", request, session=AsyncMock(), thread_exists=False)

        assert request.config == {"original": "kept"}

    @pytest.mark.asyncio
    async def test_none_result_falls_back_to_value_mutations(self, mock_user: User) -> None:
        """A handler returning None applies its in-place value mutations."""
        request = RunCreate(assistant_id="a", input={}, config={"original": "kept"})

        def _handler(_ctx: object, value: dict) -> None:
            value["config"] = {"injected_via_value": True}
            return None

        with patch(
            "agent_server.usecase.execution.run_preparation.handle_event", new_callable=AsyncMock, side_effect=_handler
        ):
            await _apply_create_run_auth(mock_user, "t", request, session=AsyncMock(), thread_exists=False)

        assert request.config == {"original": "kept", "injected_via_value": True}

    @pytest.mark.asyncio
    async def test_filter_dict_overrides_merge_into_request(self, mock_user: User) -> None:
        """Config/context keys in the returned filter dict merge over the request."""
        request = RunCreate(assistant_id="a", input={}, config={"original": "kept"})

        with patch(
            "agent_server.usecase.execution.run_preparation.handle_event",
            new_callable=AsyncMock,
            side_effect=lambda ctx, _value: (
                {"config": {"injected": True}, "context": {"injected_ctx": 2}} if ctx.action == "create_run" else None
            ),
        ):
            await _apply_create_run_auth(mock_user, "t", request, session=AsyncMock(), thread_exists=False)

        assert request.config == {"original": "kept", "injected": True}
        assert request.context == {"injected_ctx": 2}
