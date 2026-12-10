"""LicenseService 决策矩阵单测（纯函数，无 DB）：默认拒绝，全要件满足才放行。"""

import datetime as dt

import httpx
import pytest
from crawler.audiobook.license_service import evaluate_stream_license, scope_problems
from crawler.audiobook.sources.librivox import LibriVoxSource

TODAY = dt.date(2025, 6, 15)


def _scope(**overrides) -> dict:
    """全要件满足的商业在线传播 scope（含合同字段），逐项破坏构造拒绝用例。"""
    scope = {
        "contract_status": "active",
        "contract_start": TODAY - dt.timedelta(days=30),
        "contract_end": TODAY + dt.timedelta(days=30),
        "scope_status": "active",
        "right_type": "information_network_streaming",
        "allowed_actions": ["stream"],
        "territory": ["CN"],
        "commercial_allowed": True,
        "effective_from": TODAY - dt.timedelta(days=1),
        "effective_until": TODAY + dt.timedelta(days=30),
    }
    scope.update(overrides)
    return scope


def _decide(scopes=None, **overrides):
    kwargs = {
        "published": True,
        "copyright_status": "L3",
        "scopes": [_scope()] if scopes is None else scopes,
        "region": "CN",
        "today": TODAY,
        "member_allowed": True,
    }
    kwargs.update(overrides)
    return evaluate_stream_license(**kwargs)


class TestScopeProblems:
    def test_fully_valid_scope_no_problems(self):
        assert scope_problems(_scope(), TODAY, region="CN") == []

    def test_contract_status(self):
        for status in ("draft", "expired", "terminated"):
            problems = scope_problems(_scope(contract_status=status), TODAY)
            assert any("contract not active" in p for p in problems)

    def test_contract_window(self):
        future = _scope(contract_start=TODAY + dt.timedelta(days=1))
        assert "contract not yet effective" in scope_problems(future, TODAY)
        past = _scope(contract_end=TODAY - dt.timedelta(days=1))
        assert "contract expired" in scope_problems(past, TODAY)

    def test_scope_status(self):
        for status in ("expired", "revoked"):
            problems = scope_problems(_scope(scope_status=status), TODAY)
            assert any("scope not active" in p for p in problems)

    def test_effective_window(self):
        assert "scope not yet effective" in scope_problems(_scope(effective_from=None), TODAY)
        future = _scope(effective_from=TODAY + dt.timedelta(days=1))
        assert "scope not yet effective" in scope_problems(future, TODAY)
        past = _scope(effective_until=TODAY - dt.timedelta(days=1))
        assert "scope expired" in scope_problems(past, TODAY)

    def test_boundary_dates_inclusive(self):
        assert scope_problems(_scope(effective_from=TODAY, effective_until=TODAY), TODAY) == []
        assert scope_problems(_scope(contract_start=TODAY, contract_end=TODAY), TODAY) == []

    def test_territory(self):
        assert "territory undefined" in scope_problems(_scope(territory=[]), TODAY, region="CN")
        mismatch = scope_problems(_scope(territory=["US"]), TODAY, region="CN")
        assert any("does not cover region CN" in p for p in mismatch)
        # WORLDWIDE 覆盖任意地域；大小写不敏感
        assert scope_problems(_scope(territory=["WORLDWIDE"]), TODAY, region="US") == []
        assert scope_problems(_scope(territory=["cn"]), TODAY, region="cn") == []

    def test_region_none_skips_territory_filter(self):
        # 发布校验（region=None）不做地域过滤，但 territory 仍须定义
        assert scope_problems(_scope(territory=["US"]), TODAY, region=None) == []

    def test_right_type_and_actions(self):
        preview = scope_problems(_scope(right_type="preview"), TODAY)
        assert any("not online streaming" in p for p in preview)
        no_stream = scope_problems(_scope(allowed_actions=["download"]), TODAY)
        assert "allowed_actions missing stream" in no_stream
        assert "allowed_actions missing stream" in scope_problems(
            _scope(allowed_actions=None), TODAY
        )

    def test_commercial_required(self):
        assert "commercial use not allowed" in scope_problems(
            _scope(commercial_allowed=False), TODAY
        )
        assert (
            scope_problems(_scope(commercial_allowed=False), TODAY, require_commercial=False) == []
        )


class TestDecisionMatrix:
    def test_all_conditions_met_allowed(self):
        decision = _decide()
        assert decision.allowed is True
        assert decision.reasons == []

    def test_l4_also_streamable(self):
        assert _decide(copyright_status="L4").allowed is True

    def test_unpublished_denied(self):
        decision = _decide(published=False)
        assert decision.allowed is False
        assert "audiobook not published" in decision.reasons

    def test_non_streamable_levels_denied(self):
        for status in ("UNKNOWN", "PENDING_REVIEW", "L1", "L2"):
            decision = _decide(copyright_status=status)
            assert decision.allowed is False, status
            assert any("not streamable" in r for r in decision.reasons), status

    def test_member_hook_default_deny(self):
        decision = _decide(member_allowed=False)
        assert decision.allowed is False
        assert "membership entitlement not granted" in decision.reasons

    def test_no_scope_denied(self):
        decision = _decide(scopes=[])
        assert decision.allowed is False
        assert "no license scope on record" in decision.reasons

    @pytest.mark.parametrize(
        "overrides",
        [
            {"contract_status": "draft"},
            {"contract_end": TODAY - dt.timedelta(days=1)},
            {"scope_status": "revoked"},
            {"effective_until": TODAY - dt.timedelta(days=1)},
            {"territory": ["US"]},
            {"territory": []},
            {"right_type": "preview"},
            {"allowed_actions": ["download"]},
            {"commercial_allowed": False},
        ],
    )
    def test_any_broken_requirement_denied(self, overrides):
        decision = _decide(scopes=[_scope(**overrides)])
        assert decision.allowed is False
        assert decision.reasons  # 拒绝必须给出结构化原因

    def test_multiple_scopes_one_valid_allowed(self):
        decision = _decide(scopes=[_scope(scope_status="revoked"), _scope()])
        assert decision.allowed is True

    def test_all_scopes_invalid_reasons_aggregated(self):
        decision = _decide(
            scopes=[_scope(contract_status="draft"), _scope(territory=["US"])],
        )
        assert decision.allowed is False
        assert any("contract not active" in r for r in decision.reasons)
        assert any("does not cover region" in r for r in decision.reasons)

    def test_region_worldwide_scope_covers_any_region(self):
        decision = _decide(scopes=[_scope(territory=["WORLDWIDE"])], region="US")
        assert decision.allowed is True


class TestAdapterRetry:
    """采集基类限速/重试约定：429/5xx 退避重试，4xx 立即失败。"""

    async def test_retry_on_429_then_success(self):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(429)
            return httpx.Response(200, json={"books": []})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = LibriVoxSource(client, {}, delay=0.0, max_retries=2)
            data = await source._get_json(source.BASE_URL, {"format": "json"})
        assert data == {"books": []}
        assert calls["n"] == 2

    async def test_no_retry_on_400(self):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(400)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = LibriVoxSource(client, {}, delay=0.0, max_retries=2)
            with pytest.raises(httpx.HTTPStatusError):
                await source._get_json(source.BASE_URL)
        assert calls["n"] == 1

    async def test_retry_exhausted_raises(self):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(503)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = LibriVoxSource(client, {}, delay=0.0, max_retries=1)
            with pytest.raises(httpx.HTTPStatusError):
                await source._get_json(source.BASE_URL)
        assert calls["n"] == 2  # 首次 + 1 次重试


class TestLibrivoxIncremental:
    """实测约定：since 窗口内无新条目时官方 API 返回 404，适配器视为空页。"""

    async def test_since_404_treated_as_empty(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if "since" in request.url.params:
                return httpx.Response(404)
            return httpx.Response(200, json={"books": [{"id": "1", "title": "x"}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = LibriVoxSource(client, {}, delay=0.0)
            since = dt.datetime(2025, 6, 15, tzinfo=dt.UTC)
            assert [raw async for raw in source.fetch_books(since=since)] == []

    async def test_no_since_404_still_raises(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = LibriVoxSource(client, {}, delay=0.0, max_retries=0)
            with pytest.raises(httpx.HTTPStatusError):
                [raw async for raw in source.fetch_books()]
