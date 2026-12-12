"""M4 单测：搜索排序合并 / 公开限流令牌桶 / 公开字段白名单 / 指纹便捷入口（纯逻辑不出网）。"""

import datetime as dt

import pytest
from crawler.api.routers import pan
from crawler.api.routers.resfinder.sources import _credentials_ready
from crawler.resfinder import linkparse
from crawler.resfinder.search_service import _neg_iso, _sort_items


def _item(fp: str, **overrides) -> dict:
    base = {
        "id": 1,
        "fingerprint": fp,
        "title": "测试资源",
        "platform": "quark",
        "share_url": f"https://pan.quark.cn/s/{fp}",
        "access_code": "ab12",
        "category": "影视",
        "quality_score": 60,
        "alive_status": "unknown",
        "publish_time": None,
        "last_seen_at": None,
        "source_count": 1,
        "origin": "offline",
    }
    base.update(overrides)
    return base


class TestSortItems:
    def test_alive_first(self):
        items = [
            _item("dead", alive_status="dead", quality_score=100),
            _item("unknown"),
            _item("alive", alive_status="alive", quality_score=10),
        ]
        assert [it["fingerprint"] for it in _sort_items(items)] == ["alive", "unknown", "dead"]

    def test_quality_then_freshness_then_source_count(self):
        items = [
            _item("low", quality_score=50),
            _item("old", quality_score=80, publish_time="2025-01-01T00:00:00+00:00"),
            _item("new", quality_score=80, publish_time="2026-01-01T00:00:00+00:00"),
            _item(
                "multi", quality_score=80, publish_time="2026-01-01T00:00:00+00:00", source_count=3
            ),
        ]
        order = [it["fingerprint"] for it in _sort_items(items)]
        assert order == ["multi", "new", "old", "low"]

    def test_neg_iso_invalid(self):
        assert _neg_iso(None) == 0.0
        assert _neg_iso("not-a-date") == 0.0
        assert _neg_iso("2026-01-01T00:00:00+00:00") < 0


class TestPublicWhitelist:
    def test_internal_fields_stripped(self):
        item = _item("x", extra={"secret": 1})
        public = pan._public_item(item)
        assert "fingerprint" not in public
        assert "quality_score" not in public
        assert "extra" not in public
        assert public["share_url"] == item["share_url"]
        assert public["access_code"] == "ab12"


class TestRateLimiter:
    def test_burst_then_reject(self):
        limiter = pan._RateLimiter(3)
        assert all(limiter.allow("1.1.1.1") for _ in range(3))
        assert not limiter.allow("1.1.1.1")
        assert limiter.allow("2.2.2.2")  # 不同 IP 独立桶

    def test_refill_over_time(self, monkeypatch):
        clock = [1000.0]
        monkeypatch.setattr(pan.time, "monotonic", lambda: clock[0])
        limiter = pan._RateLimiter(60)  # 每秒补 1 枚
        for _ in range(60):
            assert limiter.allow("ip")
        assert not limiter.allow("ip")
        clock[0] += 2.0
        assert limiter.allow("ip")
        assert limiter.allow("ip")
        assert not limiter.allow("ip")

    def test_daily_quota(self):
        limiter = pan._RateLimiter(100)
        assert limiter.consume_daily("ip", 2)
        assert limiter.consume_daily("ip", 2)
        assert not limiter.consume_daily("ip", 2)
        assert limiter.consume_daily("other", 2)

    def test_daily_quota_zero_unlimited(self):
        limiter = pan._RateLimiter(100)
        for _ in range(10):
            assert limiter.consume_daily("ip", 0)


class TestFingerprintForUrl:
    def test_tracking_params_normalized(self):
        a = linkparse.fingerprint_for_url("https://pan.baidu.com/s/1AbCdEf?pwd=ab12&utm_source=x")
        b = linkparse.fingerprint_for_url("https://pan.baidu.com/s/1AbCdEf?pwd=ab12")
        assert a == b

    def test_magnet_case_insensitive(self):
        h = "0123456789ABCDEF0123456789ABCDEF01234567"
        a = linkparse.fingerprint_for_url(f"magnet:?xt=urn:btih:{h}&dn=test")
        b = linkparse.fingerprint_for_url(f"magnet:?xt=urn:btih:{h.lower()}")
        assert a == b


class TestCredentialsReady:
    def test_none_when_no_ref(self):
        assert _credentials_ready(None) is None
        assert _credentials_ready("") is None

    def test_env_check(self, monkeypatch):
        monkeypatch.setenv("RES_TEST_A", "1")
        monkeypatch.delenv("RES_TEST_B", raising=False)
        assert _credentials_ready("RES_TEST_A") is True
        assert _credentials_ready("RES_TEST_A,RES_TEST_B") is False


@pytest.mark.parametrize("alive", ["alive", "unknown", "dead"])
def test_sort_stable_for_single_alive(alive):
    items = [_item(f"r{i}", alive_status=alive, quality_score=i) for i in range(5)]
    order = [it["quality_score"] for it in _sort_items(items)]
    assert order == [4, 3, 2, 1, 0]


def test_datetime_iso_helpers():
    # _neg_iso 与排序对时区敏感输入不抛异常
    value = dt.datetime(2026, 1, 1, tzinfo=dt.UTC).isoformat()
    assert _neg_iso(value) == pytest.approx(-dt.datetime(2026, 1, 1, tzinfo=dt.UTC).timestamp())
