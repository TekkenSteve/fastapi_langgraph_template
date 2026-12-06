"""Run config policy: which keys are server-authoritative."""

import copy
from collections.abc import Mapping
from typing import Any

import structlog
from langchain_core.runnables.config import CONFIG_KEYS

logger = structlog.get_logger(__name__)

# Full reserved set for authenticated deployments. Without auth, only business
# user shorthand is selectable; auth principals and routing always stay server-owned.
SERVER_PINNED_IDENTITY_KEYS: frozenset[str] = frozenset(
    {"user_id", "user_display_name", "langgraph_auth_user", "langgraph_auth_user_id", "langgraph_auth_permissions"}
)
SERVER_PINNED_CONFIG_KEYS: frozenset[str] = SERVER_PINNED_IDENTITY_KEYS | {
    "thread_id",
    "run_id",
    "assistant_id",
    "graph_id",
}
USER_SHORTHAND_KEYS: frozenset[str] = frozenset({"user_id", "user_display_name"})
CHECKPOINT_KEYS: frozenset[str] = frozenset({"checkpoint_id", "checkpoint_ns", "checkpoint_map"})
_DROPPED_ROOT_KEYS: frozenset[str] = frozenset({"callbacks"})


def server_owned_config_keys(*, auth_configured: bool) -> frozenset[str]:
    """Business user shorthand is client-selectable only without an auth module."""
    return SERVER_PINNED_CONFIG_KEYS if auth_configured else SERVER_PINNED_CONFIG_KEYS - USER_SHORTHAND_KEYS


def sanitize_client_config(
    config: Mapping[str, Any] | None, *, server_owned: frozenset[str] = SERVER_PINNED_CONFIG_KEYS
) -> dict[str, Any]:
    """Normalize client shorthand and remove the supplied server-owned keys.

    Explicit configurable values win over root shorthand. JSON callbacks and
    LangGraph's internal configurable keys cannot be supplied by clients.
    """
    source = copy.deepcopy(dict(config or {}))
    configurable = source.pop("configurable", None)
    metadata = source.pop("metadata", None)
    if configurable is not None and not isinstance(configurable, Mapping):
        raise ValueError("`config.configurable` must be a mapping")
    if metadata is not None and not isinstance(metadata, Mapping):
        raise ValueError("`config.metadata` must be a mapping")
    metadata = metadata or {}
    root = {k: v for k, v in source.items() if k in CONFIG_KEYS}
    configurable = {
        **{k: v for k, v in source.items() if k not in CONFIG_KEYS and v is not None},
        **(configurable or {}),
    }
    dropped = sorted(
        {k for k in root if k in server_owned or k in _DROPPED_ROOT_KEYS}
        | {k for k in configurable if k in server_owned or k.startswith("__")}
        | {f"metadata.{k}" for k in metadata if k in server_owned}
    )
    if dropped:
        logger.warning("Dropped reserved keys from a client run config", keys=dropped)
    sanitized = {k: v for k, v in root.items() if k not in server_owned and k not in _DROPPED_ROOT_KEYS}
    sanitized["configurable"] = {
        k: v for k, v in configurable.items() if k not in server_owned and not k.startswith("__")
    }
    if metadata:
        sanitized["metadata"] = {k: v for k, v in metadata.items() if k not in server_owned}
    return sanitized


def checkpoint_coordinates(checkpoint: Mapping[str, Any] | None) -> dict[str, Any]:
    """Keep only coordinates selecting a checkpoint inside the server-pinned thread."""
    return {k: v for k, v in (checkpoint or {}).items() if k in CHECKPOINT_KEYS and v is not None}


def strip_pinned_config_keys(
    client_config: Mapping[str, Any], *, keys: frozenset[str] = SERVER_PINNED_CONFIG_KEYS
) -> dict[str, Any]:
    """Drop server-authoritative keys from a client-supplied dict.

    ``keys`` defaults to the full config set (identity + routing); pass
    ``SERVER_PINNED_IDENTITY_KEYS`` for dicts where routing keys have no defined
    meaning (the run ``context``).
    """
    return {k: v for k, v in client_config.items() if k not in keys}


def configurable_user_id(config: Mapping[str, Any] | None) -> str | None:
    """The acting user of a run, read from the server-injected identity.

    ``langgraph_auth_user`` is written by ``inject_user_context`` on every run
    and is the authority. ``configurable.user_id`` is only a fallback for
    configs built outside the request path (smoke scripts, unit tests); it must
    never be the source when the auth user is present.
    """
    configurable = (config or {}).get("configurable")
    if not isinstance(configurable, Mapping):
        return None
    identity = getattr(configurable.get("langgraph_auth_user"), "identity", None)
    if isinstance(identity, str) and identity:
        return identity
    user_id = configurable.get("user_id")
    return user_id if isinstance(user_id, str) and user_id else None
