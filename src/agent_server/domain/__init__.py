"""Agent Protocol Pydantic models"""

from agent_server.domain.assistants import (
    AgentSchemas,
    Assistant,
    AssistantCreate,
    AssistantList,
    AssistantSearchRequest,
    AssistantUpdate,
)
from agent_server.domain.crons import (
    CronCountRequest,
    CronCreate,
    CronResponse,
    CronSearchRequest,
    CronUpdate,
)
from agent_server.domain.errors import AgentProtocolError, get_error_type
from agent_server.domain.runs import Run, RunCreate, RunsCancel, RunStatus
from agent_server.domain.store import (
    StoreDeleteRequest,
    StoreGetResponse,
    StoreItem,
    StoreListNamespacesRequest,
    StoreListNamespacesResponse,
    StorePutRequest,
    StoreSearchRequest,
    StoreSearchResponse,
)
from agent_server.domain.threads import (
    Thread,
    ThreadCheckpoint,
    ThreadCheckpointPostRequest,
    ThreadCreate,
    ThreadHistoryRequest,
    ThreadList,
    ThreadPruneRequest,
    ThreadPruneResponse,
    ThreadSearchItem,
    ThreadSearchRequest,
    ThreadSearchResponse,
    ThreadState,
    ThreadStateUpdate,
    ThreadStateUpdateResponse,
    ThreadSummary,
    ThreadTTLSpec,
    ThreadUpdate,
)
from agent_server.domain.user import AuthContext, TokenPayload, User

__all__ = [
    # Assistants
    "Assistant",
    "AssistantCreate",
    "AssistantList",
    "AssistantSearchRequest",
    "AssistantUpdate",
    "AgentSchemas",
    # Threads
    "Thread",
    "ThreadSummary",
    "ThreadCreate",
    "ThreadList",
    "ThreadSearchItem",
    "ThreadSearchRequest",
    "ThreadSearchResponse",
    "ThreadState",
    "ThreadStateUpdate",
    "ThreadStateUpdateResponse",
    "ThreadCheckpoint",
    "ThreadCheckpointPostRequest",
    "ThreadHistoryRequest",
    "ThreadPruneRequest",
    "ThreadPruneResponse",
    "ThreadTTLSpec",
    # Runs
    "Run",
    "RunCreate",
    "RunsCancel",
    "RunStatus",
    # Crons
    "CronCreate",
    "CronResponse",
    "CronUpdate",
    "CronSearchRequest",
    "CronCountRequest",
    # Store
    "StorePutRequest",
    "StoreGetResponse",
    "StoreSearchRequest",
    "StoreSearchResponse",
    "StoreItem",
    "StoreDeleteRequest",
    "StoreListNamespacesRequest",
    "StoreListNamespacesResponse",
    # Errors
    "AgentProtocolError",
    "get_error_type",
    # Auth
    "User",
    "AuthContext",
    "TokenPayload",
    "ThreadUpdate",
]
