"""Unit tests for v2 event streaming namespace prefix matching and node routing."""

import pytest
from pydantic import ValidationError

from agent_server.domain.event_streaming import (
    MAX_NAMESPACE_SEGMENT_LENGTH,
    MAX_NAMESPACE_SEGMENTS,
    MAX_STREAM_NAMESPACES,
    EventStreamRequest,
)
from agent_server.usecase.streaming.v2.namespaces import NamespacePrefixes
from agent_server.usecase.streaming.v2.native_stream import _message_metadata, _with_message_routing
from agent_server.usecase.streaming.v2.protocol import build_event


class TestNamespacePrefixes:
    def test_matches_bare_node_name_and_task_suffix(self) -> None:
        matcher = NamespacePrefixes([["agent"], ["tools", "search:task-1"]])
        assert matcher.matches(["agent:abc"])
        assert matcher.matches(["agent:abc", "child:def"])
        assert matcher.matches(["tools:xyz", "search:task-1"])
        assert not matcher.matches(["tools:xyz", "search:task-2"])
        assert not matcher.matches(["other:1"])

    def test_empty_prefix_matches_everything(self) -> None:
        matcher = NamespacePrefixes([[]])
        assert matcher.matches(["any:1"])


class TestEventStreamNamespaceBounds:
    def test_rejects_too_many_prefixes(self) -> None:
        with pytest.raises(ValidationError):
            EventStreamRequest(channels=["values"], namespaces=[["a"]] * (MAX_STREAM_NAMESPACES + 1))

    def test_rejects_too_many_segments(self) -> None:
        with pytest.raises(ValidationError):
            EventStreamRequest(channels=["values"], namespaces=[["a"] * (MAX_NAMESPACE_SEGMENTS + 1)])

    def test_rejects_oversized_segment(self) -> None:
        with pytest.raises(ValidationError):
            EventStreamRequest(channels=["values"], namespaces=[["a" * (MAX_NAMESPACE_SEGMENT_LENGTH + 1)]])


class TestV2MessageRouting:
    def test_attaches_run_id_and_node_from_metadata(self) -> None:
        raw = ({"event": "text-delta", "text": "hi"}, {"run_id": "r-1", "langgraph_node": "call_model"})
        meta = _message_metadata(raw)
        routed = _with_message_routing({"namespace": []}, raw[0], meta)
        assert routed["data"]["run_id"] == "r-1"
        assert routed["node"] == "call_model"

    def test_build_event_includes_node_only_when_set(self) -> None:
        ev_with = build_event("messages", {"x": 1}, seq=1, node="agent")
        ev_without = build_event("messages", {"x": 1}, seq=2)
        assert ev_with["params"]["node"] == "agent"
        assert "node" not in ev_without["params"]
