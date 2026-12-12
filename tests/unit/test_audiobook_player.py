"""播放链路纯函数单测：Range 解析边界 + 播放 Token 签发/校验（不出网、不触库）。"""

import datetime as dt

import jwt
from crawler.api.routers.audiobook.player import (
    PLAY_TOKEN_TTL_MINUTES,
    create_play_token,
    decode_play_token,
    parse_range,
)
from crawler.core.config import settings


class TestParseRange:
    def test_no_header_returns_none(self):
        assert parse_range(None, 1000) is None
        assert parse_range("", 1000) is None

    def test_closed_interval(self):
        assert parse_range("bytes=0-99", 1000) == (0, 99)
        assert parse_range("bytes=100-199", 1000) == (100, 199)

    def test_open_ended(self):
        assert parse_range("bytes=100-", 1000) == (100, 999)

    def test_suffix_range(self):
        assert parse_range("bytes=-100", 1000) == (900, 999)
        # 后缀长度超过文件大小：从 0 开始
        assert parse_range("bytes=-5000", 1000) == (0, 999)

    def test_end_clamped_to_file_size(self):
        assert parse_range("bytes=900-5000", 1000) == (900, 999)

    def test_unsatisfiable_start_returns_none(self):
        assert parse_range("bytes=1000-", 1000) is None
        assert parse_range("bytes=2000-3000", 1000) is None

    def test_reversed_interval_returns_none(self):
        assert parse_range("bytes=500-100", 1000) is None

    def test_multi_range_unsupported(self):
        assert parse_range("bytes=0-99,200-299", 1000) is None

    def test_invalid_headers_return_none(self):
        assert parse_range("items=0-99", 1000) is None
        assert parse_range("bytes=abc-def", 1000) is None
        assert parse_range("bytes=-0", 1000) is None
        assert parse_range("bytes=-", 1000) is None

    def test_zero_file_size_returns_none(self):
        assert parse_range("bytes=0-99", 0) is None


class TestPlayToken:
    def test_roundtrip(self):
        token, expires_at = create_play_token("admin", 42, "CN")
        payload = decode_play_token(token)
        assert payload is not None
        assert payload["sub"] == "admin"
        assert payload["aid"] == 42
        assert payload["region"] == "CN"
        assert payload["typ"] == "ab_play"
        ttl = expires_at - dt.datetime.now(dt.UTC)
        assert dt.timedelta(minutes=PLAY_TOKEN_TTL_MINUTES - 1) < ttl

    def test_expired_token_rejected(self):
        now = dt.datetime.now(dt.UTC)
        token = jwt.encode(
            {
                "sub": "admin",
                "aid": 42,
                "region": "CN",
                "typ": "ab_play",
                "iat": now - dt.timedelta(minutes=20),
                "exp": now - dt.timedelta(minutes=10),
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        )
        assert decode_play_token(token) is None

    def test_wrong_typ_rejected(self):
        # 登录 Token（无 typ）不得当播放凭证使用
        token = jwt.encode(
            {"sub": "admin", "aid": 42, "exp": dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5)},
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        )
        assert decode_play_token(token) is None
        token2 = jwt.encode(
            {
                "sub": "admin",
                "aid": 42,
                "typ": "other",
                "exp": dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5),
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        )
        assert decode_play_token(token2) is None

    def test_non_int_aid_rejected(self):
        token = jwt.encode(
            {
                "sub": "admin",
                "aid": "42",
                "typ": "ab_play",
                "exp": dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5),
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
        )
        assert decode_play_token(token) is None

    def test_bad_signature_rejected(self):
        token, _ = create_play_token("admin", 42, "CN")
        assert decode_play_token(token + "x") is None
        forged = jwt.encode(
            {
                "sub": "admin",
                "aid": 42,
                "typ": "ab_play",
                "exp": dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5),
            },
            "wrong-secret",
            algorithm=settings.jwt_algorithm,
        )
        assert decode_play_token(forged) is None
