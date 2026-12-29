"""Unit tests for Redis Sentinel URL parsing and RedisManager sentinel mode."""

import pytest
from pydantic import ValidationError
from redis.asyncio.sentinel import SentinelManagedSSLConnection

from agent_server.config.settings import RedisSettings
from agent_server.infra.redis import RedisManager


class TestRedisSentinelSettings:
    def test_direct_url_returns_none_sentinel(self) -> None:
        cfg = RedisSettings(REDIS_URL="redis://user:secret@localhost:6379/0")
        assert cfg.sentinel is None
        assert cfg.redacted_url == "redis://localhost:6379"

    def test_parses_sentinel_url_with_auth_and_db(self) -> None:
        cfg = RedisSettings(
            REDIS_URL="redis+sentinel://app:pw@s1:26379,s2/mymaster/2?sentinel_username=su&sentinel_password=sp"
        )
        s = cfg.sentinel
        assert s is not None
        assert s.hosts == (("s1", 26379), ("s2", 26379))
        assert s.master_name == "mymaster"
        assert s.db == 2
        assert s.username == "app"
        assert s.password == "pw"
        assert s.sentinel_username == "su"
        assert s.sentinel_password == "sp"
        assert s.ssl is False
        assert cfg.redacted_url == "redis+sentinel://s1:26379,s2"

    def test_parses_tls_sentinel_url_and_pins_check_hostname(self) -> None:
        cfg = RedisSettings(REDIS_URL="rediss+sentinel://s1:26379/mymaster?ssl_cert_reqs=required")
        s = cfg.sentinel
        assert s is not None
        assert s.ssl is True
        assert s.ssl_options["ssl_check_hostname"] is True
        assert s.ssl_options["ssl_cert_reqs"] == "required"

    def test_rejects_tls_params_on_plaintext_scheme_without_echoing_password(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            RedisSettings(REDIS_URL="redis+sentinel://u:supersecret@s1:26379/mymaster?ssl_cert_reqs=none")
        assert "supersecret" not in str(exc_info.value)

    def test_rejects_invalid_port_and_missing_master(self) -> None:
        with pytest.raises(ValidationError):
            RedisSettings(REDIS_URL="redis+sentinel://s1:70000/mymaster")
        with pytest.raises(ValidationError):
            RedisSettings(REDIS_URL="redis+sentinel://s1:26379/")


class TestRedisManagerSentinelConnection:
    def test_connect_sentinel_tls_selects_ssl_connection_class(self) -> None:
        cfg = RedisSettings(REDIS_URL="rediss+sentinel://s1:26379/mymaster")
        sentinel_cfg = cfg.sentinel
        assert sentinel_cfg is not None
        manager = RedisManager()
        manager._connect_sentinel(sentinel_cfg)
        assert manager._sentinel is not None
        assert manager._pool is not None
        assert manager._pool.connection_class is SentinelManagedSSLConnection
