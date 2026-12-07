"""逆向验证 api-gaokao.zjzw.cn 的 signsafe 签名算法。

已知签名对来自 Playwright 抓包（probe_gaokao_network.py），
尝试常见 md5 拼接算法，命中后输出算法实现供采集器使用。

用法：uv run python scripts/probe_gaokao_sign.py
"""

import hashlib
from urllib.parse import quote, urlencode

# (URL 完整 query 中的参数，signsafe 值)
SAMPLES = [
    (
        "autosign=&like_spname=&local_batch_id=14&local_province_id=13&local_type_id=2073"
        "&page=1&platform=2&school_id=140&size=5&sp_xuanke=&special_group="
        "&uri=v1/school/special_score&year=2026",
        "687f67a5810176fa8f3b32edaf06169c",
    ),
    (
        "autosign=&local_province_id=13&local_type_id=2073&page=1&platform=2"
        "&school_id=140&size=5&uri=v1/school/province_score&year=2026",
        "a553ca7c4966e8ae75d0fdc2a55c2d0a",
    ),
    (
        "cid=1&did=140",
        "a0f2dc8aeb2acd62ec75c08fce1faa1f",
    ),
]


def parse(qs: str) -> list[tuple[str, str]]:
    return [tuple(p.split("=", 1)) for p in qs.split("&")]


def md5(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def try_algos(qs: str, target: str) -> list[str]:
    """返回所有能命中 target 的算法描述。"""
    pairs = parse(qs)
    uri = dict(pairs).get("uri", "")
    hits: list[str] = []
    # 去掉 signsafe 本身（样本里没有，但防御性处理）
    pairs = [(k, v) for k, v in pairs if k != "signsafe"]
    sorted_pairs = sorted(pairs, key=lambda kv: kv[0])

    candidates: dict[str, str] = {}
    # 1) 全参数按字母序 k=v&k=v 拼接
    candidates["sorted k=v&"] = "&".join(f"{k}={v}" for k, v in sorted_pairs)
    # 2) 全参数按字母序 k+v 拼接
    candidates["sorted k+v"] = "".join(f"{k}{v}" for k, v in sorted_pairs)
    # 3) 全参数按字母序 k=v 无分隔
    candidates["sorted k=v"] = "".join(f"{k}={v}" for k, v in sorted_pairs)
    # 4) 原顺序 k=v&k=v
    candidates["raw k=v&"] = "&".join(f"{k}={v}" for k, v in pairs)
    # 5) urlencode 排序后 query 串
    candidates["urlencode sorted"] = urlencode(sorted_pairs)
    # 6) quote 的 query 串
    candidates["quote raw"] = quote(qs)

    salts = ("", "&key", "key", "sign", "gaokao", "zjzw", "eol", "123456", "web")
    for name, body in candidates.items():
        for salt in salts:
            for template in (
                "{body}{salt}",
                "{salt}{body}",
                "uri={uri}&{body}{salt}",
                "{uri}&{body}{salt}",
                "{uri}{body}{salt}",
                "{uri}&{body}{salt}&key",
            ):
                s = template.format(uri=uri, body=body, salt=salt)
                if md5(s) == target:
                    hits.append(f"md5({template}) with body={name!r} salt={salt!r}")
    return hits


def main() -> int:
    for qs, target in SAMPLES:
        print(f"样本: {qs[:60]}... target={target}")
        hits = try_algos(qs, target)
        if hits:
            for h in hits:
                print(f"  命中! {h}")
        else:
            print("  未命中常见算法（可能含未知盐或参数过滤规则）")
    return 0


if __name__ == "__main__":
    main()
