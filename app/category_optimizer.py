from __future__ import annotations

import asyncio
import json
from collections import Counter
from typing import Any, Dict, List, Set

import httpx

from . import crawler, llm_advisor, site_scanner

SEO_TYPES = [
    "品牌词",
    "核心大词",
    "业务功能词",
    "场景/行业词",
    "语种长尾词",
    "问答/教程词",
    "泛用/待清理词",
]

SEO_TYPE_GUIDE = {
    "品牌词": "含自家品牌名，转化率最高，首页与核心页稳固即可",
    "核心大词": "行业搜索量最大的大词（如在线翻译/PDF翻译），放首页与频道主入口",
    "业务功能词": "用户明确要用的工具痛点词（如保持排版/无痕去字幕），转化最值钱，必进Title和H1",
    "场景/行业词": "带人群/商业场景的高客单词（如短剧出海/外贸合同），放解决方案页",
    "语种长尾词": "具体语种/转换组合词（如日语视频翻译/PDF译英语），靠多语种专页批量拿流量",
    "问答/教程词": "用户搜怎么弄/修复/对比的拉新词，放教程文章页并引流到工具页",
    "泛用/待清理词": "过泛或跨页堆砌的无效词（如免费/支持2GB大文件），建议替换为具体业务功能词",
}

CATEGORY_SEED_PRESETS: Dict[str, List[str]] = {
    "文档与PDF翻译": ["PDF翻译", "文档翻译", "PDF翻译保持排版", "扫描版PDF翻译", "论文翻译"],
    "视频翻译与AI视频": ["视频翻译", "视频去字幕", "AI视频配音", "视频字幕翻译", "视频人声分离"],
    "多语种/小语种互译": ["日语在线翻译", "英语在线翻译", "韩语在线翻译", "小语种翻译", "中译英翻译器"],
    "图片与图文翻译": ["图片翻译", "拍照翻译", "OCR识图翻译", "图片文字翻译在线"],
    "文本与音频语音翻译": ["在线文本翻译", "音频翻译", "语音翻译转文字", "实时语音翻译"],
    "格式转换工具": ["Word转PDF", "PDF转Word", "PPT转PDF", "PDF转PPT", "图片转PDF"],
    "行业解决方案": ["短剧出海翻译配音", "跨境电商视频翻译", "游戏本地化翻译", "外贸文档翻译"],
    "API开放平台与开发者文档": ["TTS语音合成API", "文字转语音API", "语音合成接口", "AI配音API", "翻译API接口"],
    "SEO评测与教程文章": ["PDF翻译排版错位怎么办", "视频去字幕不模糊方法", "PDF翻译软件哪个好用", "AI视频翻译软件推荐"],
    "首页与品牌总览": ["在线翻译", "AI翻译平台", "文档翻译软件", "视频翻译网站"],
}


def _pick_category_seeds(category: str, keywords: List[Dict[str, Any]], pages: List[Dict[str, Any]]) -> List[str]:
    if category in CATEGORY_SEED_PRESETS:
        return CATEGORY_SEED_PRESETS[category][:5]

    # Dynamic seed fallback for custom categories or non-fanyiyun sites
    seeds: List[str] = []
    for k in keywords:
        if k.get("priority") in ("核心大词", "业务功能词", "场景/行业词"):
            kw = (k.get("keyword") or "").strip()
            if 2 <= len(kw) <= 14 and kw not in seeds:
                seeds.append(kw)
        if len(seeds) >= 5:
            break
    if not seeds:
        for p in pages[:5]:
            h1 = (p.get("h1") or "").strip()
            if 2 <= len(h1) <= 14 and h1 not in seeds:
                seeds.append(h1)
    return seeds[:5] or [category]


async def fetch_market_hot_gaps(
    category: str,
    keywords: List[Dict[str, Any]],
    pages: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Fetch live search autocomplete suggestions (Baidu / Bing CN / 360) for this category's core seeds,
    and identify real high-demand user queries missing from the site's current category keywords.
    """
    seeds = _pick_category_seeds(category, keywords, pages)
    existing_norm: Set[str] = {(k.get("keyword") or "").strip().lower() for k in keywords}
    # Also consider full TDK text of pages in this category so we know exact vs partial gaps
    page_blob = " ".join(
        f"{p.get('title', '')} {p.get('meta_keywords', '')} {p.get('h1', '')}"
        for p in pages[:120]
    ).lower()

    engines = ["baidu", "bing_cn", "so360"]
    agg: Dict[str, Dict[str, Any]] = {}

    headers = {"User-Agent": crawler.UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(8.0, connect=5.0),
        headers=headers,
        trust_env=False,
        follow_redirects=True,
    ) as client:
        sem = asyncio.Semaphore(10)

        async def _query(eng: str, sd: str):
            async with sem:
                items = await crawler.fetch_suggest(client, eng, sd)
                return eng, sd, items

        tasks = [_query(e, s) for s in seeds for e in engines]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    for res in results:
        if isinstance(res, Exception):
            continue
        eng, sd, items = res
        for rank, kw in enumerate(items[:10], start=1):
            clean = (kw or "").strip()
            if not clean or len(clean) < 2 or len(clean) > 30:
                continue
            if crawler.NOISE_RE.search(clean):
                continue
            norm = clean.lower()
            if norm not in agg:
                agg[norm] = {
                    "keyword": clean,
                    "engines": set(),
                    "seeds": set(),
                    "best_rank": rank,
                    "hits": 0,
                }
            rec = agg[norm]
            rec["engines"].add(eng)
            rec["seeds"].add(sd)
            rec["best_rank"] = min(rec["best_rank"], rank)
            rec["hits"] += 1

    hot_list: List[Dict[str, Any]] = []
    gaps: List[Dict[str, Any]] = []
    for norm, rec in agg.items():
        score = round(len(rec["engines"]) * 25 + rec["hits"] * 8 + max(0, 11 - rec["best_rank"]) * 2, 1)
        kw_type = site_scanner.classify_keyword_priority(rec["keyword"], category, {"meta_kw"}, [])
        covered = (norm in existing_norm) or (norm in page_blob)
        entry = {
            "keyword": rec["keyword"],
            "keyword_type": kw_type,
            "score": score,
            "engines_count": len(rec["engines"]),
            "engines": ", ".join(sorted(rec["engines"])),
            "covered": covered,
        }
        hot_list.append(entry)
        if not covered:
            gaps.append(entry)

    hot_list.sort(key=lambda x: (-x["score"], x["keyword"]))
    gaps.sort(key=lambda x: (-x["score"], x["keyword"]))

    return {
        "seeds": seeds,
        "total_hot": len(hot_list),
        "gaps_count": len(gaps),
        "market_gaps": gaps[:45],
        "covered_hot": [x for x in hot_list if x["covered"]][:20],
    }


def _compute_category_diagnostics(
    category: str,
    keywords: List[Dict[str, Any]],
    pages: List[Dict[str, Any]],
) -> Dict[str, Any]:
    total_kw = len(keywords)
    total_pg = len(pages)
    type_counts = Counter(k.get("priority", "业务功能词") for k in keywords)
    status_counts = Counter(k.get("status", "已布局") for k in keywords)

    type_breakdown = []
    for t in SEO_TYPES:
        cnt = type_counts.get(t, 0)
        type_breakdown.append(
            {
                "type": t,
                "count": cnt,
                "pct": round(cnt / max(1, total_kw) * 100, 1),
                "guide": SEO_TYPE_GUIDE[t],
            }
        )

    issue_counter = Counter()
    problem_pages: List[Dict[str, Any]] = []
    for p in pages:
        iss = p.get("issues") or []
        if iss:
            for i in iss:
                k_iss = "Title重复" if i.startswith("Title与") else ("非200死链" if i.startswith("HTTP ") else i)
                issue_counter[k_iss] += 1
            problem_pages.append(p)

    # Sort problematic pages: 404/Title duplicate/missing Meta first
    def _prob_sort(p: Dict[str, Any]):
        iss = p.get("issues") or []
        sev = 0
        if p.get("http_status") != "200":
            sev -= 50
        if any("Title" in x for x in iss):
            sev -= 30
        if "缺Meta关键词" in iss:
            sev -= 15
        if "缺H1" in iss:
            sev -= 10
        return (sev, -len(iss), p.get("path", ""))

    problem_pages.sort(key=_prob_sort)

    # Calculate intuitive 0-100 health score
    score = 100
    if total_pg > 0:
        bad_ratio = len(problem_pages) / total_pg
        score -= int(bad_ratio * 35)
    if issue_counter.get("Title重复", 0) > 0:
        score -= min(22, issue_counter["Title重复"] * 4)
    if issue_counter.get("非200死链", 0) > 0:
        score -= min(15, issue_counter["非200死链"] * 10)
    noise_ratio = type_counts.get("泛用/待清理词", 0) / max(1, total_kw)
    if noise_ratio > 0.08:
        score -= min(15, int(noise_ratio * 60))
    biz_ratio = (type_counts.get("业务功能词", 0) + type_counts.get("核心大词", 0)) / max(1, total_kw)
    if biz_ratio < 0.15 and category not in ("多语种/小语种互译", "SEO评测与教程文章"):
        score -= 12
    score = max(22, min(98, score))

    return {
        "category": category,
        "total_keywords": total_kw,
        "total_pages": total_pg,
        "problem_pages_count": len(problem_pages),
        "health_score": score,
        "type_breakdown": type_breakdown,
        "status_counts": dict(status_counts),
        "issue_counts": dict(issue_counter),
        "top_problem_pages": problem_pages[:10],
        "noise_keywords": [
            k for k in keywords
            if k.get("priority") == "泛用/待清理词" or k.get("status") in ("疑似重复/泛用", "仅标题/H1未填Meta")
        ][:25],
    }


def build_rule_based_category_plan(
    domain: str,
    category: str,
    diag: Dict[str, Any],
    keywords: List[Dict[str, Any]],
    pages: List[Dict[str, Any]],
    market: Dict[str, Any],
) -> Dict[str, Any]:
    gaps = market.get("market_gaps") or []
    prob_pages = diag["top_problem_pages"]
    noise_kws = diag["noise_keywords"]

    # Build type advice
    type_advice = []
    for tb in diag["type_breakdown"]:
        t, cnt, pct = tb["type"], tb["count"], tb["pct"]
        if t == "泛用/待清理词":
            st = "需清理" if cnt > 0 else "健康"
            tip = f"发现 {cnt} 个过泛/跨页重复词，建议替换为精准业务功能词" if cnt > 0 else "暂无明显堆砌泛用词"
        elif t == "业务功能词":
            st = "健康" if cnt >= 8 else "偏少需补齐"
            tip = f"当前 {cnt} 个（{pct}%），这是最容易带来工具注册与付费转化的词型"
        elif t == "语种长尾词":
            st = "充足" if cnt >= 10 else "可扩展"
            tip = f"当前 {cnt} 个（{pct}%），适合批量铺设细分专页承接长尾搜索"
        elif t == "问答/教程词":
            st = "充足" if cnt >= 5 else "可补充"
            tip = f"当前 {cnt} 个（{pct}%），可用教程/FAQ 拦截还在找方法的新用户"
        else:
            st = "正常" if cnt > 0 else "可按需补充"
            tip = tb["guide"]
        type_advice.append({"type": t, "count": cnt, "pct": pct, "status": st, "tip": tip})

    # Build replace_list
    replace_list = []
    for idx, nk in enumerate(noise_kws[:8]):
        sample_url = (nk.get("sample_urls") or [{}])[0].get("url", "")
        cand = gaps[idx] if idx < len(gaps) else None
        replace_list.append(
            {
                "old_keyword": nk["keyword"],
                "new_keyword": cand["keyword"] if cand else f"{category}在线免费工具",
                "keyword_type": cand["keyword_type"] if cand else "业务功能词",
                "target_url": sample_url or (pages[0]["url"] if pages else ""),
                "reason": (
                    f"该词在全站出现 {nk.get('page_count', 1)} 页，属于过泛或错位词，无法精准拿排名；建议替换为真实搜索热词"
                    if nk.get("page_count", 1) >= 5
                    else "原词过于泛化或仅停留在标题中未规范入Meta，建议替换为高转化功能词"
                ),
                "priority": "P0-立即替换" if idx < 4 else "P1-建议替换",
            }
        )

    # Build add_list from live market gaps
    default_url = (prob_pages[0]["url"] if prob_pages else (pages[0]["url"] if pages else f"https://{domain}/"))
    add_list = []
    for idx, g in enumerate(gaps[:12]):
        add_list.append(
            {
                "keyword": g["keyword"],
                "keyword_type": g["keyword_type"],
                "recommended_url": default_url,
                "placement": "Title + Meta Keywords + H1" if idx < 5 else "Meta Keywords + 页面FAQ/正文",
                "reason": f"实时抓取自 {g['engines']} 真实搜索下拉热词（热度分 {g['score']}），当前本分类尚未覆盖",
                "priority": "P0-高优补齐" if idx < 5 else "P1-重点补齐",
            }
        )

    # Build page TDK rewrites for top problematic pages
    page_tdk_rewrites = []
    for idx, p in enumerate(prob_pages[:5]):
        if p.get("http_status") != "200":
            continue
        h1_hint = p.get("h1") or p.get("sub_category") or category
        top_g = [g["keyword"] for g in gaps[idx * 2 : idx * 2 + 4]]
        kw_join = ",".join(dict.fromkeys([h1_hint] + top_g))
        page_tdk_rewrites.append(
            {
                "url": p["url"],
                "issue": "、".join(p.get("issues") or ["TDK可进一步聚焦"]),
                "current_title": p.get("title") or "（空）",
                "suggested_title": f"{h1_hint}_免费在线{top_g[0] if top_g else category} - 翻译云",
                "current_keywords": p.get("meta_keywords") or "（未填写）",
                "suggested_keywords": kw_join,
                "suggested_description": f"翻译云提供专业在线{h1_hint}服务，支持{'、'.join(top_g[:3]) or category}，保持原始排版不乱码，免费在线一键处理。",
                "suggested_h1": f"在线{h1_hint}——免费高效无损处理",
                "reason": f"针对该页存在的问题（{'、'.join(p.get('issues') or [])}），重写为聚焦页面真实功能的独立 TDK，避免与其他页撞标题。",
            }
        )

    top_issues_str = "、".join(f"{k}({v}页)" for k, v in list(diag["issue_counts"].items())[:4]) or "暂无严重技术异常"
    diagnosis_summary = (
        f"「{category}」共有 {diag['total_pages']} 个页面、{diag['total_keywords']} 个去重 SEO 关键词。"
        f"当前主要问题：{top_issues_str}；同时全网实时拉取到 {market.get('gaps_count', 0)} 个用户真正在搜但本分类未覆盖的热词，建议优先替换错位/泛用词并修复撞车页面的独立 TDK。"
    )

    return {
        "mode": "rule",
        "model": "内置SEO诊断规则引擎",
        "category": category,
        "health_score": diag["health_score"],
        "diagnosis_summary": diagnosis_summary,
        "type_breakdown": diag["type_breakdown"],
        "keyword_type_advice": type_advice,
        "replace_list": replace_list,
        "add_list": add_list,
        "page_tdk_rewrites": page_tdk_rewrites,
        "action_checklist": [
            f"第1步：优先修复本分类中标红的 {min(5, len(page_tdk_rewrites))} 个核心问题页的 Title、Meta Keywords 与 Canonical。",
            "第2步：对照「旧词替换清单」，删掉过泛或跨页撞车的兜底词，换上精准业务功能词。",
            "第3步：点击「一键加入待上线词库」，将「缺失热词补齐清单」沉淀到系统里，按周逐页更新并重新扫描验收。",
        ],
        "market_seeds": market.get("seeds", []),
        "market_gaps": gaps[:25],
    }


async def generate_category_optimization(
    scan: Dict[str, Any],
    category: str,
    keywords: List[Dict[str, Any]],
    pages: List[Dict[str, Any]],
    settings: Dict[str, str],
    fetch_market_hot: bool = True,
) -> Dict[str, Any]:
    diag = _compute_category_diagnostics(category, keywords, pages)
    market = (
        await fetch_market_hot_gaps(category, keywords, pages)
        if fetch_market_hot
        else {"seeds": [], "total_hot": 0, "gaps_count": 0, "market_gaps": [], "covered_hot": []}
    )

    fallback = build_rule_based_category_plan(
        domain=scan.get("domain", "www.fanyiyun.com"),
        category=category,
        diag=diag,
        keywords=keywords,
        pages=pages,
        market=market,
    )

    provider = settings.get("llm_provider", "deepseek")
    api_key = (settings.get("llm_api_key") or "").strip()
    model = (settings.get("llm_model") or "").strip()
    base_url = settings.get("llm_base_url") or ""
    llm_ready = settings.get("llm_enabled") == "true" and (bool(api_key) or provider == "ollama") and bool(model)

    if not llm_ready:
        return fallback

    # Prepare concise, high-signal context for LLM
    type_dist_lines = [
        f"- {tb['type']}: {tb['count']} 词 ({tb['pct']}%)" for tb in diag["type_breakdown"]
    ]
    sample_by_type: Dict[str, List[str]] = {}
    for k in keywords:
        t = k.get("priority", "业务功能词")
        arr = sample_by_type.setdefault(t, [])
        if len(arr) < 10:
            arr.append(f"{k['keyword']}({k.get('page_count', 1)}页)")

    # Include core pages + worst problem pages (up to 10 pages total)
    chosen_pages: List[Dict[str, Any]] = []
    seen_u: Set[str] = set()
    for p in diag["top_problem_pages"][:7] + pages[:5]:
        if p["url"] not in seen_u and p.get("http_status") == "200":
            seen_u.add(p["url"])
            chosen_pages.append(p)
        if len(chosen_pages) >= 8:
            break

    pages_brief = [
        {
            "url": p["url"],
            "sub_category": p.get("sub_category", ""),
            "title": (p.get("title") or "")[:90],
            "meta_keywords": (p.get("meta_keywords") or "")[:140],
            "meta_description": (p.get("meta_description") or "")[:150],
            "h1": (p.get("h1") or "")[:70],
            "h2_list": (p.get("h2_list") or "")[:140],
            "issues": p.get("issues") or [],
        }
        for p in chosen_pages
    ]

    gaps_brief = [
        f"{g['keyword']} [{g['keyword_type']}, 热度{g['score']}]"
        for g in (market.get("market_gaps") or [])[:28]
    ]

    prompt = f"""你是服务于非 SEO 专业运营/产品负责人的资深中文 SEO 顾问。
请针对站点 {scan.get('site_url')} 下的业务分类「{category}」，用**通俗大白话**输出一份**直接可复制执行的 SEO 关键词优化与替换方案**。

【分类现状】
- 页面总数：{diag['total_pages']} 页（其中有 SEO 体检问题：{diag['problem_pages_count']} 页）
- 去重 SEO 关键词总数：{diag['total_keywords']} 个
- SEO 体检问题汇总：{json.dumps(diag['issue_counts'], ensure_ascii=False)}
- 6+1 词型分布：
{chr(10).join(type_dist_lines)}
- 各词型现有词抽样：{json.dumps(sample_by_type, ensure_ascii=False)}

【本分类重点问题页 / 代表页面（真实线上 TDK）】
{json.dumps(pages_brief, ensure_ascii=False)}

【刚从百度/Bing/360 实时抓到的全网热搜缺口词（用户真正在搜、但本分类尚未覆盖）】
{chr(10).join(gaps_brief) or '（无）'}

【输出要求】
请严格只输出一个合法 JSON 对象（不要 markdown 代码块，不要额外解释，字符串内部用中文引号「」避免双引号冲突），结构如下：
{{
  "diagnosis_summary": "3~4句大白话总评：一针见血指出本分类目前最致命的1~2个问题（如错位标题/撞标题/缺高转化业务词/缺Meta词）以及改完后的直接收益",
  "health_score": 0到100整数,
  "keyword_type_advice": [
    {{"type": "核心大词", "status": "健康/偏少/需调整", "tip": "一句大白话说明该词型在本分类的现状和建议"}},
    {{"type": "业务功能词", "status": "...", "tip": "..."}},
    {{"type": "场景/行业词", "status": "...", "tip": "..."}},
    {{"type": "语种长尾词", "status": "...", "tip": "..."}},
    {{"type": "问答/教程词", "status": "...", "tip": "..."}},
    {{"type": "泛用/待清理词", "status": "...", "tip": "..."}}
  ],
  "replace_list": [
    {{
      "old_keyword": "当前页面里不合适/错位/过泛的旧词",
      "new_keyword": "建议替换成的精准新词",
      "keyword_type": "业务功能词/核心大词/场景/行业词/语种长尾词/问答/教程词",
      "target_url": "具体对应页面完整URL",
      "reason": "大白话解释为什么要换（30~60字）",
      "priority": "P0-立即替换 或 P1-建议替换"
    }}
  ],
  "add_list": [
    {{
      "keyword": "建议补齐的高价值新词（优先从全网热搜缺口词里精选）",
      "keyword_type": "业务功能词/核心大词/场景/行业词/语种长尾词/问答/教程词",
      "recommended_url": "建议放进哪个页面URL（或写「建议新建专题/教程页」）",
      "placement": "Title + Meta Keywords / H1 / 正文FAQ",
      "reason": "大白话说明这个词为什么能带来精准流量",
      "priority": "P0-高优补齐 或 P1-重点补齐"
    }}
  ],
  "page_tdk_rewrites": [
    {{
      "url": "需要改写的具体页面URL（从上面的代表页面中挑选最急需改的3~6个）",
      "issue": "该页目前的问题简述",
      "current_title": "当前线上Title",
      "suggested_title": "可直接替换的新Title（25~34字，核心词靠前，结尾带 - 翻译云）",
      "current_keywords": "当前线上Meta Keywords",
      "suggested_keywords": "可直接替换的6~8个精准Meta关键词，英文逗号分隔",
      "suggested_description": "可直接替换的Meta Description（80~120字，自然融入核心词与痛点）",
      "suggested_h1": "可直接替换的H1主标题（与Title互补）",
      "reason": "大白话说明改写思路与预期提升"
    }}
  ],
  "action_checklist": [
    "第1步：最先改什么（具体到URL）",
    "第2步：接下来改什么",
    "第3步：如何复查验收"
  ]
}}
请确保：
1. replace_list 给出 5~8 条最值得替换的词（reason 简练控制在 35 字以内）；
2. add_list 给出 6~10 条高价值缺失词（reason 控制在 30 字以内）；
3. page_tdk_rewrites 给出 3~5 个最急需改写的真实页面（每个页面给出的 suggested_title/keywords/description/h1 必须严格匹配该页实际工具功能，绝不能张冠李戴，reason 控制在 35 字以内）；
4. 全部文案精炼、直白、不写废话，字符串内严禁出现英文双引号 "（请用「」替代）。
"""

    spec = llm_advisor.PROVIDER_MAP.get((provider or "").lower().strip(), llm_advisor.PROVIDER_MAP["custom"])
    resolved_url = llm_advisor.resolve_base_url(provider, base_url)
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        base_payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "你是资深SEO顾问，擅长用大白话给业务团队出可直接复制替换的SEO改版方案。严格只输出单个合法JSON对象。",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.25,
            "max_tokens": 8192,
        }
        if (provider or "").lower().strip() == "deepseek":
            base_payload["thinking"] = {"type": "disabled"}

        r = await llm_advisor._smart_request(
            "POST",
            f"{resolved_url}/chat/completions",
            provider,
            resolved_url,
            timeout=95.0,
            headers=headers,
            json={**base_payload, "response_format": {"type": "json_object"}},
        )
        if r.status_code in (400, 422):
            clean_payload = {k: v for k, v in base_payload.items() if k != "thinking"}
            r = await llm_advisor._smart_request(
                "POST",
                f"{resolved_url}/chat/completions",
                provider,
                resolved_url,
                timeout=95.0,
                headers=headers,
                json=clean_payload,
            )
        r.raise_for_status()
        content = (r.json()["choices"][0]["message"].get("content") or "").strip()
        parsed = llm_advisor._parse_llm_json(content)

        # Merge counts into LLM's keyword_type_advice so UI always shows exact real numbers
        cnt_map = {tb["type"]: (tb["count"], tb["pct"]) for tb in diag["type_breakdown"]}
        merged_type_advice = []
        for item in parsed.get("keyword_type_advice") or fallback["keyword_type_advice"]:
            t = item.get("type", "")
            c, pct = cnt_map.get(t, (0, 0.0))
            merged_type_advice.append(
                {
                    "type": t,
                    "count": c,
                    "pct": pct,
                    "status": item.get("status", "正常"),
                    "tip": item.get("tip", SEO_TYPE_GUIDE.get(t, "")),
                }
            )

        return {
            "mode": "llm",
            "model": f"{spec['name']} / {model}",
            "category": category,
            "health_score": int(parsed.get("health_score") or diag["health_score"]),
            "diagnosis_summary": parsed.get("diagnosis_summary") or fallback["diagnosis_summary"],
            "type_breakdown": diag["type_breakdown"],
            "keyword_type_advice": merged_type_advice,
            "replace_list": parsed.get("replace_list") or fallback["replace_list"],
            "add_list": parsed.get("add_list") or fallback["add_list"],
            "page_tdk_rewrites": parsed.get("page_tdk_rewrites") or fallback["page_tdk_rewrites"],
            "action_checklist": parsed.get("action_checklist") or fallback["action_checklist"],
            "market_seeds": market.get("seeds", []),
            "market_gaps": (market.get("market_gaps") or [])[:25],
        }
    except Exception as e:
        fallback["llm_error"] = f"{type(e).__name__}: {str(e)[:150]}"
        return fallback
