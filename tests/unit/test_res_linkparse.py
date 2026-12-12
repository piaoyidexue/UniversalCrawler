"""linkparse 纯函数单测：平台识别/归一化/提取码/磁力/标题/分类/质量分矩阵。"""

import datetime as dt

import pytest
from crawler.resfinder import linkparse

NOW = dt.datetime(2025, 6, 1, tzinfo=dt.UTC)


class TestClassifyPlatform:
    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            ("https://pan.baidu.com/s/1AbCdEf", "baidu"),
            ("https://yun.baidu.com/share/link?uk=123&shareid=456", "baidu"),
            ("https://pan.quark.cn/s/abc123", "quark"),
            ("https://www.alipan.com/s/abc123", "alipan"),
            ("https://www.aliyundrive.com/s/abc123", "alipan"),
            ("https://115.com/s/abc123", "115"),
            ("https://115cdn.com/s/abc123", "115"),
            ("https://pan.xunlei.com/s/abc123", "xunlei"),
            ("https://drive.uc.cn/s/abc123", "uc"),
            ("https://uc.cn/s/abc123", "uc"),
            ("https://cloud.189.cn/t/abc123", "tianyi"),
            ("https://cloud.189.cn/web/share?code=abc123", "tianyi"),
            ("https://www.123pan.com/s/abc123", "123"),
            ("https://123684.com/s/abc123", "123"),
            ("https://123865.com/s/abc123", "123"),
            ("https://yun.139.com/s/abc123", "cmcc"),
            ("https://caiyun.feixin.10086.cn/s/abc123", "cmcc"),
            ("https://drive.google.com/file/d/1AbC/view", "gdrive"),
            ("https://drive.google.com/open?id=1AbC", "gdrive"),
            ("https://drive.google.com/drive/u/0/folders/1AbC", "gdrive"),
            ("https://1drv.ms/f/s!abc", "onedrive"),
            ("https://contoso.sharepoint.com/:f:/g/personal/abc", "onedrive"),
            ("https://onedrive.live.com/?id=abc", "onedrive"),
            ("https://www.dropbox.com/scl/fi/abc/file.zip?rlkey=x", "dropbox"),
            ("https://www.dropbox.com/sh/abc/def", "dropbox"),
            ("https://www.dropbox.com/s/abc/file.zip", "dropbox"),
            ("magnet:?xt=urn:btih:0123456789ABCDEF0123456789ABCDEF01234567", "magnet"),
            ("https://example.com/file.zip", "other"),
        ],
    )
    def test_classify(self, url, expected):
        assert linkparse.classify_platform(url) == expected


class TestNormalizeUrl:
    def test_baidu_keep_pwd_drop_tracking(self):
        url = "https://pan.baidu.com/s/1AbC?pwd=ab12&utm_source=weibo#frag"
        assert linkparse.normalize_url(url, "baidu") == "https://pan.baidu.com/s/1AbC?pwd=ab12"

    def test_trailing_slash_stripped(self):
        assert (
            linkparse.normalize_url("https://pan.quark.cn/s/abc123/", "quark")
            == "https://pan.quark.cn/s/abc123"
        )

    def test_trailing_cjk_punctuation(self):
        assert (
            linkparse.normalize_url("https://pan.baidu.com/s/1abc。", "baidu")
            == "https://pan.baidu.com/s/1abc"
        )

    def test_magnet_lowercase_hash_only(self):
        url = "magnet:?xt=urn:btih:0123456789ABCDEF0123456789ABCDEF01234567&dn=test&tr=x"
        assert (
            linkparse.normalize_url(url, "magnet")
            == "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
        )

    def test_gdrive_open_keep_id_resourcekey(self):
        url = "https://drive.google.com/open?id=1AbC&resourcekey=0-xyz&usp=sharing"
        assert (
            linkparse.normalize_url(url, "gdrive")
            == "https://drive.google.com/open?id=1AbC&resourcekey=0-xyz"
        )

    def test_gdrive_path_preserved(self):
        url = "https://drive.google.com/file/d/1AbC/view?usp=sharing"
        assert linkparse.normalize_url(url, "gdrive") == "https://drive.google.com/file/d/1AbC/view"

    def test_tianyi_keep_code(self):
        url = "https://cloud.189.cn/web/share?code=abc123&utm=x"
        assert (
            linkparse.normalize_url(url, "tianyi") == "https://cloud.189.cn/web/share?code=abc123"
        )

    def test_scheme_host_lowercased_path_case_kept(self):
        assert (
            linkparse.normalize_url("HTTPS://PAN.BAIDU.COM/s/1AbC", "baidu")
            == "https://pan.baidu.com/s/1AbC"
        )


class TestExtractLinks:
    def test_explicit_code(self):
        text = "https://pan.baidu.com/s/1abc 提取码: ab12"
        links = linkparse.extract_links(text)
        assert len(links) == 1
        assert links[0].access_code == "ab12"
        assert links[0].platform == "baidu"

    def test_code_before_link(self):
        text = "提取码：ab12 链接 https://pan.baidu.com/s/1abc"
        assert linkparse.extract_links(text)[0].access_code == "ab12"

    def test_bare_four_char_line(self):
        text = "链接: https://pan.baidu.com/s/1xyz\nab12\n"
        assert linkparse.extract_links(text)[0].access_code == "ab12"

    def test_pwd_param_as_code(self):
        text = "https://pan.baidu.com/s/1AbCdEf?pwd=8f2k&utm_source=x"
        link = linkparse.extract_links(text)[0]
        assert link.access_code == "8f2k"
        assert link.url == "https://pan.baidu.com/s/1AbCdEf?pwd=8f2k"

    def test_no_code(self):
        assert linkparse.extract_links("https://pan.quark.cn/s/abc")[0].access_code is None

    def test_dedup_tracking_variants(self):
        text = "https://pan.baidu.com/s/1abc?utm_source=a https://pan.baidu.com/s/1abc?utm_source=b"
        assert len(linkparse.extract_links(text)) == 1

    def test_multiple_links(self):
        text = "https://pan.baidu.com/s/1abc https://pan.quark.cn/s/def"
        links = linkparse.extract_links(text)
        assert {link.platform for link in links} == {"baidu", "quark"}

    def test_magnet_extracted(self):
        text = "magnet:?xt=urn:btih:0123456789ABCDEF0123456789ABCDEF01234567&dn=x"
        links = linkparse.extract_links(text)
        assert len(links) == 1
        assert links[0].platform == "magnet"
        assert "btih:0123456789abcdef" in links[0].url

    def test_other_platform_dropped(self):
        assert linkparse.extract_links("https://example.com/a https://example.org/b") == []

    def test_code_outside_window_not_associated(self):
        text = "https://pan.baidu.com/s/1abc " + "x" * 300 + " 提取码: zz99"
        assert linkparse.extract_links(text)[0].access_code is None

    def test_empty_text(self):
        assert linkparse.extract_links("") == []


class TestTitleAndCategory:
    def test_clean_title_noise_and_whitespace(self):
        assert linkparse.clean_title("【4K电影】流浪地球2 (2023)  蓝光") == "流浪地球2 蓝光"

    def test_clean_title_truncate(self):
        assert len(linkparse.clean_title("a" * 600, max_len=100)) == 100

    def test_clean_title_empty(self):
        assert linkparse.clean_title("") == ""

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("流浪地球2 4K蓝光", "影视"),
            ("三体小说 epub 全集", "电子书"),
            ("Python 入门教程", "课程"),
            ("Office 激活工具", "软件"),
            ("三体广播剧 全季", "音频"),
            ("随便什么东西", "其他"),
        ],
    )
    def test_guess_category(self, title, expected):
        assert linkparse.guess_category(title) == expected

    def test_title_norm(self):
        assert linkparse.title_norm("  Hello   World  ") == "hello world"


class TestQualityScore:
    def test_full_with_code_fresh(self):
        assert linkparse.quality_score("完整标题", "ab12", "baidu", 1, NOW, NOW) == 85

    def test_missing_code_deducts(self):
        assert linkparse.quality_score("完整标题", None, "baidu", 1, NOW, NOW) == 65

    def test_code_not_required_platform(self):
        assert linkparse.quality_score("完整标题", None, "quark", 1, NOW, NOW) == 85

    def test_multi_source_capped_at_20(self):
        assert linkparse.quality_score("完整标题", "ab12", "baidu", 4, NOW, NOW) == 100
        assert linkparse.quality_score("完整标题", "ab12", "baidu", 100, NOW, NOW) == 100

    def test_old_resource_no_freshness(self):
        old = NOW - dt.timedelta(days=180)
        assert linkparse.quality_score("完整标题", "ab12", "baidu", 1, old, NOW) == 55

    def test_short_title_no_completeness(self):
        assert linkparse.quality_score("ab", "ab12", "baidu", 1, NOW, NOW) == 55

    def test_no_publish_time(self):
        assert linkparse.quality_score("完整标题", "ab12", "baidu") == 55

    def test_naive_publish_time_treated_as_utc(self):
        naive = NOW.replace(tzinfo=None)
        assert linkparse.quality_score("完整标题", "ab12", "baidu", 1, naive, NOW) == 85


class TestFingerprint:
    def test_fingerprint_for_url_normalizes_tracking(self):
        a = linkparse.fingerprint_for_url("https://pan.baidu.com/s/1abc?utm_source=x")
        b = linkparse.fingerprint_for_url("https://pan.baidu.com/s/1abc")
        assert a == b

    def test_fingerprint_for_url_magnet_case_insensitive(self):
        upper = "magnet:?xt=urn:btih:0123456789ABCDEF0123456789ABCDEF01234567"
        lower = upper.lower()
        assert linkparse.fingerprint_for_url(upper) == linkparse.fingerprint_for_url(lower)

    def test_fingerprint_matches_manual_pipeline(self):
        url = "https://pan.quark.cn/s/abc123/"
        manual = linkparse.fingerprint(
            linkparse.normalize_url(url, linkparse.classify_platform(url))
        )
        assert linkparse.fingerprint_for_url(url) == manual

    def test_different_urls_different_fingerprints(self):
        assert linkparse.fingerprint_for_url(
            "https://pan.baidu.com/s/1abc"
        ) != linkparse.fingerprint_for_url("https://pan.baidu.com/s/1def")
