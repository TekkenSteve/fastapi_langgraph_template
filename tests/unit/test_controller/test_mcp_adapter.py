"""Unit tests for the MCP streamable HTTP adapter (/mcp)."""

from datetime import UTC, datetime

import pytest
from mcp.shared.exceptions import McpError

from agent_server.controller.http.mcp_adapter import (
    _map_wait_body,
    _origin_allowed,
    clean_tool_name,
    cors_origin_settings,
    inline_json_schema,
    parse_tools_cursor,
    tool_name_for_assistant,
)
from agent_server.domain.assistants import Assistant
from agent_server.usecase.execution.run_waiters import ERROR_KEY


def _assistant(assistant_id: str, name: str) -> Assistant:
    now = datetime.now(UTC)
    return Assistant(
        assistant_id=assistant_id,
        name=name,
        graph_id="agent",
        config={},
        context={},
        user_id="u1",
        version=1,
        metadata={},
        created_at=now,
        updated_at=now,
    )


class TestToolNaming:
    def test_clean_tool_name_normalizes_and_bounds(self) -> None:
        assert clean_tool_name("My Agent / v1!") == "My_Agent_v1"
        assert clean_tool_name("!!!") == "assistant"
        assert len(clean_tool_name("a" * 200)) == 128

    def test_disambiguates_duplicate_names_and_scales_linearly(self) -> None:
        taken: set[str] = set()
        counters: dict[tuple[str, int], int] = {}
        names = []
        for idx in range(50):
            # Share the same 8-char prefix to exercise numbered fallback + shared counters.
            a = _assistant(f"aaaaaaaa-{idx:04d}-0000-0000-000000000000", "dup")
            name = tool_name_for_assistant(a, taken, counters=counters)
            taken.add(name)
            names.append(name)
        assert names[0] == "dup"
        assert names[1] == "dup_aaaaaaaa"
        assert names[2] == "dup_aaaaaaaa_2"
        assert len(set(names)) == 50


class TestOriginCheck:
    def test_default_cors_allows_loopback_and_rejects_external_origin(self) -> None:
        origins, regex = cors_origin_settings(None)
        assert origins == []
        assert regex is None
        assert _origin_allowed(None, origins, regex)
        assert _origin_allowed("http://localhost:3000", origins, regex)
        assert _origin_allowed("http://127.0.0.1:8080", origins, regex)
        assert not _origin_allowed("https://evil.example", origins, regex)

    def test_explicit_cors_origin_and_regex_allowed(self) -> None:
        origins, regex = cors_origin_settings(
            {"allow_origins": ["https://app.example"], "allow_origin_regex": r"https://.*\.trusted\.example"}
        )
        assert _origin_allowed("https://app.example", origins, regex)
        assert _origin_allowed("https://sub.trusted.example", origins, regex)
        assert not _origin_allowed("https://other.example", origins, regex)


class TestCursorAndSchemas:
    def test_parse_tools_cursor(self) -> None:
        assert parse_tools_cursor(None) == 0
        assert parse_tools_cursor("50") == 50
        with pytest.raises(McpError):
            parse_tools_cursor("-1")
        with pytest.raises(McpError):
            parse_tools_cursor("abc")

    def test_inline_json_schema_resolves_defs(self) -> None:
        schema = {
            "type": "object",
            "properties": {"item": {"$ref": "#/$defs/Item"}},
            "$defs": {"Item": {"type": "object", "properties": {"id": {"type": "string"}}}},
        }
        inlined = inline_json_schema(schema)
        assert "$defs" not in inlined
        assert inlined["properties"]["item"]["properties"]["id"] == {"type": "string"}

    def test_map_wait_body_handles_success_error_and_interrupt(self) -> None:
        ok = _map_wait_body({"answer": 42})
        assert ok.isError is False
        err = _map_wait_body({ERROR_KEY: {"error": "Boom", "message": "failed"}})
        assert err.isError is True
        interrupted = _map_wait_body({"__interrupt__": [{"value": "approve?"}]})
        assert interrupted.isError is True
