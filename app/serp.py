from __future__ import annotations

import urllib.parse
from typing import Dict, List, Tuple

import httpx

EXCLUDED_DOMAINS = {
    "baike.baidu.com", "zhidao.baidu.com", "tieba.baidu.com", "baijiahao.baidu.com",
    "zhihu.com", "www.zhihu.com", "zhuanlan.zhihu.com", "csdn.net", "blog.csdn.net",
    "jianshu.com", "www.jianshu.com", "bilibili.com", "www.bilibili.com",
    "youtube.com", "www.youtube.com", "wikipedia.org", "en.wikipedia.org",
    "zh.wikipedia.org", "reddit.com", "www.reddit.com", "quora.com",
    "www.quora.com", "facebook.com", "twitter.com", "x.com", "instagram.com",
    "apps.apple.com", "play.google.com", "douyin.com", "www.douyin.com",
    # Domestic news portals, forums & dictionaries (not direct SaaS/tool competitors)
    "sohu.com", "www.sohu.com", "163.com", "www.163.com", "m.163.com",
    "sina.com.cn", "news.sina.com.cn", "qq.com", "news.qq.com", "new.qq.com",
    "hupu.com", "bbs.hupu.com", "eastday.com", "qiye.eastday.com", "ctdsb.net",
    "www.ctdsb.net", "dict.youdao.com", "bk.taobao.com", "weibo.com",
    "toutiao.com", "www.toutiao.com", "thepaper.cn", "www.thepaper.cn",
}


def _root_host(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


async def _query_serper(client: httpx.AsyncClient, api_key: str, query: str) -> List[Dict[str, str]]:
    r = await client.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        json={"q": query, "gl": "cn", "hl": "zh-cn", "num": 10},
    )
    r.raise_for_status()
    data = r.json()
    return [
        {"url": item.get("link", ""), "name": item.get("title", "")[:40]}
        for item in data.get("organic", [])
        if item.get("link")
    ]


async def _query_bocha(client: httpx.AsyncClient, api_key: str, query: str) -> List[Dict[str, str]]:
    # Bocha is a domestic CN API; bypass overseas proxies for fast direct connection
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as direct_client:
        r = await direct_client.post(
            "https://api.bochaai.com/v1/web-search",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"query": query, "freshness": "noLimit", "summary": False, "count": 10},
        )
    r.raise_for_status()
    data = r.json()
    pages = data.get("data", {}).get("webPages", {}).get("value", []) or data.get("webPages", {}).get("value", [])
    return [
        {"url": item.get("url", ""), "name": item.get("name", "")[:40]}
        for item in pages
        if item.get("url")
    ]


async def _query_tavily(client: httpx.AsyncClient, api_key: str, query: str) -> List[Dict[str, str]]:
    r = await client.post(
        "https://api.tavily.com/search",
        headers={"Content-Type": "application/json"},
        json={"api_key": api_key, "query": query, "max_results": 10, "search_depth": "basic"},
    )
    r.raise_for_status()
    data = r.json()
    return [
        {"url": item.get("url", ""), "name": item.get("title", "")[:40]}
        for item in data.get("results", [])
        if item.get("url")
    ]


async def _query_serpapi_google(client: httpx.AsyncClient, api_key: str, query: str) -> List[Dict[str, str]]:
    is_zh = any("\u4e00" <= ch <= "\u9fff" for ch in query)
    params = {
        "engine": "google",
        "q": query,
        "api_key": api_key,
        "hl": "zh-cn" if is_zh else "en",
        "gl": "cn" if is_zh else "us",
    }
    r = await client.get("https://serpapi.com/search.json", params=params)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code >= 400 or data.get("error"):
        raise RuntimeError(data.get("error") or f"HTTP {r.status_code}")
    return [
        {"url": item.get("link", ""), "name": item.get("title", "")[:40]}
        for item in data.get("organic_results", [])
        if item.get("link")
    ]


async def _query_serpapi_baidu(client: httpx.AsyncClient, api_key: str, query: str) -> List[Dict[str, str]]:
    params = {
        "engine": "baidu",
        "q": query,
        "api_key": api_key,
    }
    r = await client.get("https://serpapi.com/search.json", params=params)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code >= 400 or data.get("error"):
        raise RuntimeError(data.get("error") or f"HTTP {r.status_code}")
    return [
        {"url": item.get("link", ""), "name": item.get("title", "")[:40]}
        for item in data.get("organic_results", [])
        if item.get("link")
    ]


def get_provider_key(settings: Dict[str, str], provider: str) -> str:
    p = (provider or "").lower().strip()
    if p in ("serpapi", "serpapi_baidu"):
        return (settings.get("serp_key_serpapi") or settings.get("serp_api_key") or "").strip()
    if p == "bocha":
        return (settings.get("serp_key_bocha") or settings.get("serp_api_key") or "").strip()
    if p == "serper":
        return (settings.get("serp_key_serper") or settings.get("serp_api_key") or "").strip()
    if p == "tavily":
        return (settings.get("serp_key_tavily") or settings.get("serp_api_key") or "").strip()
    return (settings.get("serp_api_key") or "").strip()


async def discover_competitors(
    provider: str,
    api_key: str,
    core_keywords: List[str],
    own_url: str,
    max_competitors: int = 8,
    extra_keys: Dict[str, str] = None,
) -> Tuple[List[Dict[str, str]], str]:
    """
    Use configured SERP API to discover real top-ranking competitor URLs.
    Supports 'auto_dual' (Bocha for CN + Serper for Google/Global, merged & deduplicated).
    Returns (list of {'url', 'name', 'source'}, status_note).
    """
    provider = (provider or "none").lower().strip()
    api_key = (api_key or "").strip()
    extra_keys = extra_keys or {}

    if provider == "none":
        return [], "未启用 SERP 自动发现竞品"

    own_root = _root_host(own_url)
    seen_roots = {own_root}
    discovered: List[Dict[str, str]] = []

    query_fn_map = {
        "serper": _query_serper,
        "bocha": _query_bocha,
        "tavily": _query_tavily,
        "serpapi": _query_serpapi_google,
        "serpapi_baidu": _query_serpapi_baidu,
    }

    queries = [k.strip() for k in core_keywords if k.strip()][:3]
    errors: List[str] = []

    def add_items(items: List[Dict[str, str]], src_tag: str, cap: int = None) -> int:
        added = 0
        limit = cap if cap is not None else max_competitors
        for it in items:
            if len(discovered) >= max_competitors or added >= limit:
                break
            u = it["url"]
            host = urllib.parse.urlparse(u).netloc.lower()
            root = _root_host(u)
            if not host or root in seen_roots or host in EXCLUDED_DOMAINS:
                continue
            seen_roots.add(root)
            discovered.append(
                {
                    "url": u,
                    "name": it["name"] or host,
                    "source": f"serp:{src_tag}",
                }
            )
            added += 1
        return added

    if provider == "auto_dual":
        bocha_key = (extra_keys.get("bocha") or "").strip()
        serper_key = (extra_keys.get("serper") or "").strip()
        if not bocha_key and not serper_key:
            return [], "未配置博查或 Serper API Key，跳过自动发现竞品"

        used_engines = []
        per_engine_cap = max(2, (max_competitors + 1) // 2)
        bocha_added = 0
        serper_added = 0

        async with httpx.AsyncClient(timeout=15.0) as client:
            for q in queries:
                if len(discovered) >= max_competitors:
                    break
                is_zh = any("\u4e00" <= ch <= "\u9fff" for ch in q)
                plan = []
                if is_zh and bocha_key and bocha_added < per_engine_cap:
                    plan.append(("bocha", bocha_key, _query_bocha, per_engine_cap - bocha_added))
                if serper_key and serper_added < per_engine_cap:
                    plan.append(("serper", serper_key, _query_serper, per_engine_cap - serper_added))
                if not plan and bocha_key and bocha_added < max_competitors:
                    plan.append(("bocha", bocha_key, _query_bocha, max_competitors - len(discovered)))
                if not plan and serper_key and serper_added < max_competitors:
                    plan.append(("serper", serper_key, _query_serper, max_competitors - len(discovered)))

                for eng_name, eng_key, fn, cap in plan:
                    if len(discovered) >= max_competitors or cap <= 0:
                        break
                    try:
                        items = await fn(client, eng_key, q)
                        if items and eng_name not in used_engines:
                            used_engines.append(eng_name)
                        n = add_items(items, eng_name, cap=cap)
                        if eng_name == "bocha":
                            bocha_added += n
                        else:
                            serper_added += n
                    except Exception as e:
                        err_txt = str(e).strip() or type(e).__name__
                        errors.append(f"{eng_name}({q}): {err_txt[:60]}")

        if errors and not discovered:
            return [], f"双引擎 SERP 查询失败: {'; '.join(errors)}"
        eng_label = " + ".join(used_engines) if used_engines else "bocha/serper"
        return discovered, f"已通过双引擎 ({eng_label}) 自动发现 {len(discovered)} 个竞品站点（博查 {bocha_added} + Serper {serper_added}）"

    if not api_key:
        return [], "未配置 SERP API Key，跳过自动发现竞品"

    fn = query_fn_map.get(provider)
    if not fn:
        return [], f"不支持的 SERP 服务商: {provider}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        for q in queries:
            try:
                items = await fn(client, api_key, q)
                add_items(items, provider)
            except Exception as e:
                err_txt = str(e).strip() or type(e).__name__
                errors.append(f"{q}: {err_txt[:60]}")
            if len(discovered) >= max_competitors:
                break

    if errors and not discovered:
        return [], f"SERP 查询失败 ({provider}): {'; '.join(errors)}"
    return discovered, f"已通过 {provider} 自动发现 {len(discovered)} 个竞品站点"


async def test_serp_connection(
    provider: str,
    api_key: str = "",
    extra_keys: Dict[str, str] = None,
) -> Dict[str, object]:
    items, note = await discover_competitors(
        provider=provider,
        api_key=api_key,
        core_keywords=["AI视频翻译", "ai video translator"] if provider == "auto_dual" else ["AI视频翻译"],
        own_url="https://example.com",
        max_competitors=4,
        extra_keys=extra_keys,
    )
    ok = len(items) > 0
    return {"ok": ok, "message": note, "sample_count": len(items), "samples": items}
