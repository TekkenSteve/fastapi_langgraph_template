"""Unit tests for thread search extract JSON path parsing and resolution."""

import pytest

from agent_server.domain.json_path import (
    MAX_EXTRACT_PATH_LENGTH,
    MAX_EXTRACT_PATH_STEPS,
    parse_extract_path,
    resolve_extract_path,
)


class TestParseExtractPath:
    def test_parses_root_keys_and_indexes(self) -> None:
        assert parse_extract_path("values.messages[-1].content") == ("values", ["messages", -1, "content"])
        assert parse_extract_path("metadata.owner") == ("metadata", ["owner"])
        assert parse_extract_path("interrupts.task1[0]") == ("interrupts", ["task1", 0])

    def test_rejects_unknown_root(self) -> None:
        with pytest.raises(ValueError, match="must start with"):
            parse_extract_path("config.secret")

    def test_rejects_malformed_path(self) -> None:
        with pytest.raises(ValueError, match="malformed"):
            parse_extract_path("values..messages")
        with pytest.raises(ValueError, match="malformed"):
            parse_extract_path("values[abc]")

    def test_rejects_path_exceeding_max_length(self) -> None:
        long_path = "values." + "a" * MAX_EXTRACT_PATH_LENGTH
        with pytest.raises(ValueError, match=str(MAX_EXTRACT_PATH_LENGTH)):
            parse_extract_path(long_path)

    def test_rejects_path_exceeding_max_steps(self) -> None:
        too_many_steps = "values" + ".a" * (MAX_EXTRACT_PATH_STEPS + 1)
        with pytest.raises(ValueError, match=str(MAX_EXTRACT_PATH_STEPS)):
            parse_extract_path(too_many_steps)


class TestResolveExtractPath:
    def test_resolves_nested_dicts_and_lists(self) -> None:
        sources = {
            "values": {"messages": [{"content": "first"}, {"content": "last"}]},
            "metadata": {"team": "core", "_internal": "hidden"},
            "interrupts": {},
        }
        assert resolve_extract_path(sources, parse_extract_path("values.messages[-1].content")) == "last"
        assert resolve_extract_path(sources, parse_extract_path("values.messages[0].content")) == "first"
        assert resolve_extract_path(sources, parse_extract_path("values.messages[99].content")) is None
        assert resolve_extract_path(sources, parse_extract_path("metadata._internal")) is None
        assert resolve_extract_path(sources, parse_extract_path("values.missing.deep")) is None
