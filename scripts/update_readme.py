#!/usr/bin/env python3
"""Fetch live AI subscription & API transit prices from DaCong Compare and update README.md."""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
DATA_PATH = ROOT / "data" / "latest-prices.json"

RADAR_URL = "https://sierra666com.com/.well-known/price-radar.json"
TRANSIT_URL = "https://sierra666com.com/api/transit"
USER_AGENT = "DaCong-AI-Price-Radar-GitHubBot/1.0 (+https://sierra666com.com)"

PRIORITY_SLUGS = [
    "chatgpt-plus",
    "chatgpt-plus-account",
    "chatgpt-team",
    "chatgpt-pro",
    "chatgpt-go",
    "claude-pro",
    "claude-pro-account",
    "claude-max",
    "gemini-pro",
    "gemini-ultra-account",
    "gemini-student",
    "supergrok",
    "cursor-pro",
    "perplexity-pro",
    "midjourney-std",
    "telegram-premium",
    "suno-pro",
    "github-copilot",
    "windsurf-pro",
    "codex-free",
]

START_MARKER = "<!-- LIVE_PRICES_START -->"
END_MARKER = "<!-- LIVE_PRICES_END -->"


def fetch_json(url: str) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fmt_cny(val: Any) -> str:
    if val is None:
        return "-"
    num = float(val)
    if 0 < num < 0.1:
        return f"¥{num:.4f}"
    return f"¥{num:.2f}"


def fmt_zhe(val: Any) -> str:
    if val is None:
        return "-"
    num = float(val)
    if num <= 0:
        return "免费"
    if num < 0.1:
        return "< 0.1 折"
    return f"{num:.2f} 折"


def esc_md(text: Any) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ").strip()


def build_live_section(radar: Dict[str, Any], transit: Dict[str, Any]) -> str:
    counts = radar.get("counts") or {}
    updated_at = str(radar.get("generated_at") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    date_label = updated_at[:16].replace("T", " ") + " UTC"

    products: List[Dict[str, Any]] = radar.get("products") or []
    by_slug = {p.get("slug"): p for p in products if p.get("slug")}

    selected_prods: List[Dict[str, Any]] = []
    seen_slugs = set()
    for slug in PRIORITY_SLUGS:
        p = by_slug.get(slug)
        if p and p.get("comparable_lowest_cny") is not None:
            selected_prods.append(p)
            seen_slugs.add(slug)

    remaining = [
        p
        for p in products
        if p.get("slug") not in seen_slugs
        and not str(p.get("slug", "")).startswith("auto-")
        and p.get("comparable_lowest_cny") is not None
    ]
    remaining.sort(key=lambda x: (-int(x.get("in_stock_count") or 0), float(x.get("comparable_lowest_cny") or 99999)))
    for p in remaining:
        if len(selected_prods) >= 20:
            break
        selected_prods.append(p)

    lines: List[str] = [
        f"## 📊 每日实时行情快照（更新于 `{date_label}`）",
        "",
        (
            f"> 当前线上共聚合 **{counts.get('in_stock_offers', 0):,}** 条在售报价 · "
            f"**{counts.get('active_channels', 0)}** 家活跃渠道 · "
            f"**{counts.get('transit_stations', 0)}** 家 API 中转站 · "
            f"**{counts.get('products_with_offers', 0)}** 个标准比价套餐。"
            "（所有最低价均按统一合规口径计算，已剔除高风险与 ¥0.02 引流价）"
        ),
        "",
        "### 1. 热门 AI 订阅实时比价（ChatGPT / Claude / Gemini / Grok / Cursor）",
        "",
        "| 套餐名称 | 合规最低价 | 市场中位价 | 官价参考 | 在售报价数 | 实时详情 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]

    for p in selected_prods:
        name = esc_md(p.get("name"))
        low = fmt_cny(p.get("comparable_lowest_cny"))
        med = fmt_cny(p.get("median_cny"))
        off = fmt_cny(p.get("official_price_cny"))
        cnt = int(p.get("in_stock_count") or 0)
        url = str(p.get("url") or f"https://sierra666com.com/product/{p.get('slug')}")
        lines.append(f"| **{name}** | **{low}** | {med} | {off} | {cnt} 条 | [查看全部渠道 →]({url}) |")

    # API Transit highlights: pick lowest effective_zhe per distinct (standard_model, station_name), max 15 rows
    rows = transit.get("model_rows") or []
    valid_rows = [
        r
        for r in rows
        if r.get("input_cny_per_1m") is not None
        and float(r.get("input_cny_per_1m") or 0) > 0
        and r.get("effective_zhe") is not None
    ]
    valid_rows.sort(
        key=lambda r: (
            float(r.get("effective_zhe") if r.get("effective_zhe") is not None else 999999),
            float(r.get("input_cny_per_1m") or 999999),
        )
    )

    picked_transit: List[Dict[str, Any]] = []
    seen_models: Dict[str, int] = {}
    for r in valid_rows:
        mdl = str(r.get("standard_model") or "")
        if seen_models.get(mdl, 0) >= 2:
            continue
        seen_models[mdl] = seen_models.get(mdl, 0) + 1
        picked_transit.append(r)
        if len(picked_transit) >= 15:
            break

    lines.extend(
        [
            "",
            "### 2. AI API 中转站旗舰模型真实折数参考（元 / 百万 Token）",
            "",
            "| 中转站 | 模型（原始 ID） | 充值比例 / 分组 | 输入单价 | 输出单价 | 缓存读价 | 相对官价 |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: |",
        ]
    )

    for r in picked_transit:
        st_name = esc_md(r.get("station_name"))
        mdl_lbl = esc_md(r.get("model_label") or r.get("standard_model"))
        raw_id = esc_md(r.get("raw_model_name") or r.get("standard_model"))
        grp = esc_md(r.get("group_name") or "default")
        if len(grp) > 20:
            grp = grp[:19] + "…"
        rr = r.get("recharge_ratio")
        ratio_str = f"1元=${rr} · {grp}"
        in_p = fmt_cny(r.get("input_cny_per_1m"))
        out_p = fmt_cny(r.get("output_cny_per_1m"))
        cmode = r.get("cache_pricing_mode") or "unknown"
        if cmode == "free":
            cache_str = "免费 (¥0)"
        elif cmode == "explicit" and r.get("cache_input_cny_per_1m") is not None:
            cache_str = fmt_cny(r.get("cache_input_cny_per_1m"))
        elif cmode == "fallback_input":
            cache_str = "同普通输入"
        else:
            cache_str = "未知"
        zhe_str = fmt_zhe(r.get("effective_zhe"))
        lines.append(
            f"| **{st_name}** | {mdl_lbl} (`{raw_id}`) | {ratio_str} | **{in_p}** | {out_p} | {cache_str} | **{zhe_str}** |"
        )

    lines.extend(
        [
            "",
            "👉 完整 100+ 型号与月费计算器（支持缓存命中率核算）：[访问大葱 API 中转站折数榜 →](https://sierra666com.com/transit)",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    radar = fetch_json(RADAR_URL)
    transit = fetch_json(TRANSIT_URL)

    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    archive = {
        "updated_at": radar.get("generated_at"),
        "source": "https://sierra666com.com",
        "counts": radar.get("counts"),
        "products": radar.get("products"),
        "transit_model_count": len(transit.get("model_rows") or []),
    }
    DATA_PATH.write_text(json.dumps(archive, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    live_md = build_live_section(radar, transit)
    readme_text = README_PATH.read_text(encoding="utf-8")
    pattern = re.compile(rf"{re.escape(START_MARKER)}.*?{re.escape(END_MARKER)}", re.S)
    replacement = f"{START_MARKER}\n{live_md}\n{END_MARKER}"
    if not pattern.search(readme_text):
        raise RuntimeError("Missing LIVE_PRICES markers in README.md")
    new_readme = pattern.sub(lambda _: replacement, readme_text, count=1)
    README_PATH.write_text(new_readme, encoding="utf-8")
    print(
        f"Updated README.md & data/latest-prices.json: "
        f"{len(radar.get('products') or [])} products, {len(transit.get('model_rows') or [])} transit rows."
    )


if __name__ == "__main__":
    main()
