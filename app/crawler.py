from __future__ import annotations

import asyncio
import json
import re
import urllib.parse
from collections import Counter, defaultdict
from html import unescape
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple

import httpx

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

NOISE_RE = re.compile(
    r"(有码|无码|有吗视频|未亡人|色情|成人|porn|hentai|三级|伦理|情色|在线观看\.com|中文乱码|博彩|赌博|六合彩)",
    re.I,
)

# Universal SEO seed expansion modifiers (works for any industry, not hardcoded to one vertical)
ZH_MODIFIERS_FAST = [
    "", "软件", "工具", "在线", "免费", "ai", "网站", "app", "怎么", "哪个好用",
]
ZH_MODIFIERS_STANDARD = [
    "", "软件", "工具", "在线", "免费", "ai", "网站", "app", "插件", "网页版",
    "免费软件", "在线免费", "推荐", "哪个好用", "怎么弄", "教程", "方法",
    "批量", "api", "开源", "电脑", "手机", "无水印", "一键",
]
ZH_PREFIXES_STANDARD = ["免费", "在线", "ai", "如何", "怎么"]

EN_MODIFIERS_FAST = ["", "online", "free", "ai", "tool", "software", "app", "best"]
EN_MODIFIERS_STANDARD = [
    "", "online", "free", "online free", "ai", "tool", "software", "app",
    "best", "api", "batch", "no watermark", "github", "how to",
]
EN_PREFIXES_STANDARD = ["free ", "ai ", "best ", "how to "]

# Universal Search Intent Dictionaries
HOWTO_TERMS = [
    "怎么", "如何", "教程", "方法", "步骤", "能不能", "可以", "为什么", "咋", "攻略",
    "how to", "can i", "without", "tutorial", "guide", "way to",
]
FREE_ONLINE_TERMS = [
    "免费", "在线", "网页", "免安装", "网站", "破解", "白嫖", "无水印",
    "free", "online", "web", "no watermark", "no signup", "unlimited",
]
TOOL_COMMERCIAL_TERMS = [
    "软件", "工具", "app", "插件", "神器", "平台", "器", "下载", "电脑", "手机",
    "ios", "安卓", "mac", "windows", "推荐", "哪个好用", "好用", "排行", "价格", "收费",
    "tool", "software", "app", "website", "generator", "best", "pro", "remover", "translator",
]
B2B_SCENARIO_TERMS = [
    "短剧", "出海", "跨境", "电商", "外贸", "批量", "api", "企业", "混剪", "二创",
    "影视", "解说", "网课", "课程", "会议", "纪录片", "电影", "动漫", "商业", "团队",
    "batch", "api", "enterprise", "ecommerce", "localization", "bulk", "workflow",
]
LANG_TERMS = [
    "英文", "英语", "中文", "日语", "日文", "韩语", "韩文", "泰语", "西班牙语", "西语",
    "俄语", "法语", "德语", "粤语", "越南语", "印尼语", "阿拉伯语", "葡萄牙语", "外语",
    "多语言", "双语", "中英", "中日", "中韩", "英译中", "中译英",
    "english", "spanish", "chinese", "japanese", "korean", "french", "german", "bilingual",
]
TECH_FEATURE_TERMS = [
    "硬字幕", "软字幕", "内嵌", "无痕", "不模糊", "无损", "自动", "一键", "框选",
    "水印", "文字", "logo", "配音", "口型", "对口型", "声音克隆", "实时", "提取",
    "合成", "压制", "srt", "mkv", "mp4", "开源", "本地", "高清", "4k", "ai",
    "hardcoded", "burned", "dubbing", "lip sync", "voice cloning", "watermark", "hd", "4k",
]
ECOSYSTEM_TERMS = [
    "剪映", "pr", "premiere", "capcut", "heygen", "rask", "veed", "kapwing", "blipcut",
    "鬼手", "ghostcut", "绘影", "zeemo", "讯飞", "网易", "沉浸式", "hitpaw", "media.io",
    "vmake", "迅捷", "美图", "开拍", "佐糖", "ffmpeg", "github", "python", "ps", "ae",
    "bilibili", "b站", "抖音", "快手", "小红书", "youtube", "油管", "tiktok", "netflix",
    "微信", "小程序", "edge", "chrome",
]


def is_chinese_text(s: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", s))


def expand_seeds(core_keywords: List[str], lang_mode: str = "both", depth: str = "standard") -> Tuple[List[str], List[str]]:
    """
    Generate expanded Chinese and English seed lists from user's core keywords.
    """
    zh_cores = []
    en_cores = []
    for kw in core_keywords:
        k = kw.strip()
        if not k:
            continue
        if is_chinese_text(k):
            zh_cores.append(k)
        else:
            en_cores.append(k.lower())

    zh_seeds: List[str] = []
    en_seeds: List[str] = []

    if lang_mode in ("zh", "both") and zh_cores:
        mods = ZH_MODIFIERS_FAST if depth == "fast" else ZH_MODIFIERS_STANDARD
        seen = set()
        for core in zh_cores:
            for m in mods:
                cand = f"{core}{m}" if m and not core.endswith(m) else core
                if cand not in seen:
                    seen.add(cand)
                    zh_seeds.append(cand)
            if depth in ("standard", "deep"):
                for p in ZH_PREFIXES_STANDARD:
                    if not core.startswith(p):
                        cand = f"{p}{core}"
                        if cand not in seen:
                            seen.add(cand)
                            zh_seeds.append(cand)

    if lang_mode in ("en", "both") and en_cores:
        mods = EN_MODIFIERS_FAST if depth == "fast" else EN_MODIFIERS_STANDARD
        seen = set()
        for core in en_cores:
            for m in mods:
                cand = f"{core} {m}".strip() if m and m not in core else core
                if cand not in seen:
                    seen.add(cand)
                    en_seeds.append(cand)
            if depth in ("standard", "deep"):
                for p in EN_PREFIXES_STANDARD:
                    if not core.startswith(p.strip()):
                        cand = f"{p}{core}".strip()
                        if cand not in seen:
                            seen.add(cand)
                            en_seeds.append(cand)

    # Cap seeds gently for predictable latency
    cap_zh = 25 if depth == "fast" else (70 if depth == "standard" else 110)
    cap_en = 18 if depth == "fast" else (40 if depth == "standard" else 65)
    return zh_seeds[:cap_zh], en_seeds[:cap_en]


async def fetch_suggest(client: httpx.AsyncClient, engine: str, seed: str) -> List[str]:
    q = urllib.parse.quote(seed)
    results: List[str] = []
    try:
        if engine == "baidu":
            r = await client.get(f"https://suggestion.baidu.com/su?wd={q}&action=opensearch")
            text = r.content.decode("gbk", errors="ignore")
            data = json.loads(text)
            if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list):
                results = data[1]
        elif engine == "bing_cn":
            r = await client.get(f"https://api.bing.com/osjson.aspx?query={q}&mkt=zh-CN")
            data = r.json()
            if isinstance(data, list) and len(data) >= 2:
                results = data[1]
        elif engine == "bing_en":
            r = await client.get(f"https://api.bing.com/osjson.aspx?query={q}&mkt=en-US")
            data = r.json()
            if isinstance(data, list) and len(data) >= 2:
                results = data[1]
        elif engine == "google_cn":
            r = await client.get(
                f"https://suggestqueries.google.com/complete/search?client=firefox&hl=zh-CN&q={q}"
            )
            data = r.json()
            if isinstance(data, list) and len(data) >= 2:
                results = data[1]
        elif engine == "google_en":
            r = await client.get(
                f"https://suggestqueries.google.com/complete/search?client=firefox&hl=en&q={q}"
            )
            data = r.json()
            if isinstance(data, list) and len(data) >= 2:
                results = data[1]
        elif engine == "so360":
            r = await client.get(
                f"https://sug.so.360.cn/suggest?encodein=utf-8&encodeout=utf-8&format=json&word={q}"
            )
            data = r.json()
            for item in data.get("result", []):
                w = item.get("word")
                if w:
                    results.append(w)
        elif engine == "bilibili":
            r = await client.get(f"https://s.search.bilibili.com/main/suggest?term={q}")
            data = r.json()
            for item in data.get("result", {}).get("tag", []):
                w = item.get("value") or item.get("term")
                if w:
                    results.append(w)
        elif engine == "youtube":
            r = await client.get(
                f"https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=zh-CN&q={q}"
            )
            data = r.json()
            if isinstance(data, list) and len(data) >= 2:
                results = data[1]
        elif engine == "youtube_en":
            r = await client.get(
                f"https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=en&q={q}"
            )
            data = r.json()
            if isinstance(data, list) and len(data) >= 2:
                results = data[1]
    except Exception:
        return []

    cleaned: List[str] = []
    for item in results:
        if isinstance(item, str):
            s = re.sub(r"\s+", " ", item).strip()
            if s and len(s) <= 80 and not NOISE_RE.search(s):
                cleaned.append(s)
    return cleaned


def extract_meta_content(html: str, attr_name: str, attr_val: str) -> str:
    pattern = rf'<meta[^>]*{attr_name}\s*=\s*["\']{re.escape(attr_val)}["\'][^>]*>'
    for tag in re.findall(pattern, html, re.I):
        m = re.search(r'content\s*=\s*["\'](.*?)["\']', tag, re.S | re.I)
        if m:
            return unescape(re.sub(r"\s+", " ", m.group(1)).strip())
    return ""


def parse_html_seo(html: str) -> Dict[str, Any]:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    title = unescape(re.sub(r"\s+", " ", title_m.group(1)).strip()) if title_m else ""

    meta_kw = extract_meta_content(html, "name", "keywords")
    meta_desc = extract_meta_content(html, "name", "description")

    canonical_m = re.search(
        r'<link[^>]*rel\s*=\s*["\']canonical["\'][^>]*href\s*=\s*["\']([^"\']+)["\']',
        html,
        re.I,
    )
    canonical = canonical_m.group(1).strip() if canonical_m else ""
    hreflangs = re.findall(r'<link[^>]*hreflang\s*=\s*["\']([^"\']+)["\']', html, re.I)

    schemas: List[str] = []
    for block in re.findall(
        r'<script[^>]*type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.S | re.I,
    ):
        for t in re.findall(r'"@type"\s*:\s*"([^"]+)"', block):
            schemas.append(t)
    schemas = sorted(set(schemas))

    clean = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.S | re.I)
    clean = re.sub(r"<style[^>]*>.*?</style>", " ", clean, flags=re.S | re.I)
    clean = re.sub(r"<noscript[^>]*>.*?</noscript>", " ", clean, flags=re.S | re.I)

    def get_tags(tag_name: str, limit: int) -> List[str]:
        raw = re.findall(rf"<{tag_name}[^>]*>(.*?)</{tag_name}>", clean, re.S | re.I)
        out = []
        for c in raw:
            txt = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", c))).strip()
            if txt:
                out.append(txt)
        return out[:limit]

    h1s = get_tags("h1", 5)
    h2s = get_tags("h2", 20)
    h3s = get_tags("h3", 25)

    body_text = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", clean))).strip()

    # Compute transparent 0-100 Technical SEO Score
    score = 0
    if 15 <= len(title) <= 65:
        score += 18
    elif title:
        score += 10
    if 50 <= len(meta_desc) <= 180:
        score += 14
    elif meta_desc:
        score += 7
    if meta_kw:
        score += 6
    if len(h1s) == 1:
        score += 14
    elif len(h1s) > 1:
        score += 8
    if len(h2s) >= 3:
        score += 10
    elif h2s:
        score += 5
    if canonical:
        score += 10
    if any(s in schemas for s in ("FAQPage", "HowTo")):
        score += 12
    elif schemas:
        score += 6
    if len(body_text) >= 2500:
        score += 12
    elif len(body_text) >= 1000:
        score += 7
    elif len(body_text) >= 300:
        score += 3
    if len(set(hreflangs)) >= 2:
        score += 4

    return {
        "title": title,
        "title_len": len(title),
        "meta_keywords": meta_kw,
        "meta_description": meta_desc,
        "desc_len": len(meta_desc),
        "h1": " | ".join(h1s[:3]),
        "h2_list": " | ".join(h2s[:8]),
        "h1_arr": h1s,
        "h2_arr": h2s,
        "h3_arr": h3s,
        "canonical": canonical,
        "hreflang_count": len(set(hreflangs)),
        "schemas": ", ".join(schemas),
        "body_len": len(body_text),
        "body_text": body_text,
        "tech_score": min(100, score),
    }


DIRECT_SUGGEST_ENGINES = {"baidu", "so360", "bilibili", "bing_cn", "bing_en"}

DOMESTIC_DOMAIN_HINTS = (
    ".cn", "fanyiyun.com", "jollytoday.com", "huiyingzimu.com", "iflyrec.com",
    "youdao.com", "kaipai.com", "550wai.cn", "xunjieshipin.com", "picwish.cn",
    "aliyun.com", "volcengine.com", "baidu.com", "qq.com", "163.com", "sohu.com",
    "sina.com", "feishu.cn", "dingtalk.com", "wps.cn", "jianying.com", "meitu.com",
    "bilibili.com", "douyin.com", "xiaohongshu.com", "zhihu.com", "csdn.net",
    "aihub.cn", "qianzhifang.com", "reccloud.cn", "yijian.com", "immersivetranslate.com",
)


def _is_likely_domestic(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return any(host.endswith(h) or h in host for h in DOMESTIC_DOMAIN_HINTS)


async def audit_page(
    direct_client: httpx.AsyncClient,
    proxy_client: httpx.AsyncClient,
    url: str,
    name: str,
    is_own: bool = False,
    source: str = "manual",
) -> Dict[str, Any]:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    # Domestic sites try direct first then proxy; overseas sites try proxy first then direct
    clients_order = (
        [direct_client, proxy_client, direct_client]
        if _is_likely_domestic(url)
        else [proxy_client, direct_client, proxy_client]
    )

    last_err = ""
    for attempt, client in enumerate(clients_order):
        try:
            r = await client.get(url, follow_redirects=True)
            if r.status_code == 200:
                seo = parse_html_seo(r.text)
                return {
                    "name": name or urllib.parse.urlparse(url).netloc,
                    "is_own": 1 if is_own else 0,
                    "source": source,
                    "url": url,
                    "http_status": "200",
                    **seo,
                }
            last_err = f"HTTP {r.status_code}"
            if r.status_code in (404, 410):
                break
        except Exception as e:
            err_msg = str(e).strip()
            last_err = f"{type(e).__name__}: {err_msg[:60]}" if err_msg else type(e).__name__
        await asyncio.sleep(0.5 * (attempt + 1))

    return {
        "name": name or urllib.parse.urlparse(url).netloc,
        "is_own": 1 if is_own else 0,
        "source": source,
        "url": url,
        "http_status": f"ERR: {last_err}",
        "title": "",
        "title_len": 0,
        "meta_keywords": "",
        "meta_description": "",
        "desc_len": 0,
        "h1": "",
        "h2_list": "",
        "h1_arr": [],
        "h2_arr": [],
        "h3_arr": [],
        "canonical": "",
        "hreflang_count": 0,
        "schemas": "",
        "body_len": 0,
        "body_text": "",
        "tech_score": 0,
    }


def classify_intent(kw: str) -> Tuple[str, str]:
    low = kw.lower()
    tags = []
    if any(t in low for t in HOWTO_TERMS):
        tags.append("问答/教程意图")
    if any(t in low for t in FREE_ONLINE_TERMS):
        tags.append("免费/在线诉求")
    if any(t in low for t in B2B_SCENARIO_TERMS):
        tags.append("垂直场景/出海B端")
    if any(t in low for t in LANG_TERMS):
        tags.append("特定语种/双语")
    if any(t in low for t in TECH_FEATURE_TERMS):
        tags.append("核心技术/细分功能")
    if any(t in low for t in TOOL_COMMERCIAL_TERMS):
        tags.append("工具选型/商业转化")
    if any(t in low for t in ECOSYSTEM_TERMS):
        tags.append("含平台/竞品/生态词")
    if not tags:
        tags.append("核心泛词")

    priority = [
        "问答/教程意图",
        "垂直场景/出海B端",
        "特定语种/双语",
        "免费/在线诉求",
        "工具选型/商业转化",
        "核心技术/细分功能",
        "含平台/竞品/生态词",
        "核心泛词",
    ]
    primary = next((p for p in priority if p in tags), tags[0])
    return primary, " | ".join(tags)


def check_coverage(kw: str, lang: str, own_page: Dict[str, Any]) -> str:
    low = kw.lower().strip()
    tdk_h_blob = " ".join(
        [
            own_page.get("title", ""),
            own_page.get("meta_keywords", ""),
            own_page.get("meta_description", ""),
            " ".join(own_page.get("h1_arr", [])),
            " ".join(own_page.get("h2_arr", [])),
            " ".join(own_page.get("h3_arr", [])),
        ]
    ).lower()
    body_blob = own_page.get("body_text", "").lower()

    if not body_blob and not tdk_h_blob:
        return "完全缺失(Gap)"

    if low in tdk_h_blob:
        return "TDK/标题精确覆盖"
    if low in body_blob:
        return "仅正文精确提及"

    if lang == "zh":
        no_space = low.replace(" ", "")
        if no_space in tdk_h_blob.replace(" ", ""):
            return "TDK/标题精确覆盖"
        if no_space in body_blob.replace(" ", ""):
            return "仅正文精确提及"
        parts = [p for p in low.split() if len(p) >= 2]
        if len(parts) >= 2 and all(p in tdk_h_blob for p in parts):
            return "TDK拆分覆盖"
        if len(parts) >= 2 and all(p in body_blob for p in parts):
            return "正文拆分覆盖"
        return "完全缺失(Gap)"
    else:
        stops = {"from", "to", "a", "an", "the", "in", "on", "of", "for", "with", "how", "and", "or", "is"}
        toks = [t for t in re.findall(r"[a-z0-9]+", low) if len(t) > 1 and t not in stops]
        if toks and all(t in tdk_h_blob for t in toks):
            return "TDK拆分覆盖"
        if toks and all(t in body_blob for t in toks):
            return "正文拆分覆盖"
        return "完全缺失(Gap)"


async def run_full_crawl(
    target_url: str,
    core_keywords: List[str],
    competitor_items: List[Dict[str, str]],
    lang_mode: str = "both",
    depth: str = "standard",
    zh_engines: Optional[List[str]] = None,
    en_engines: Optional[List[str]] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Executes:
      1. Own target URL + competitor URLs HTML TDK/Schema audit
      2. Dynamic seed expansion + multi-engine autocomplete crawl (+ optional Level-2 recursion in deep mode)
      3. Relevance filtering, heat scoring, intent classification, coverage & gap computation
    Returns: (summary_dict, keyword_rows, audit_rows_without_body)
    """
    def report(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    zh_engines = zh_engines or ["baidu", "bing_cn", "google_cn", "so360", "bilibili", "youtube"]
    en_engines = en_engines or ["google_en", "bing_en", "youtube_en"]

    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    is_planning_mode = not (target_url or "").strip()

    report(
        12,
        f"新页面规划模式：正在审计 {len(competitor_items)} 个竞品页面的 TDK 与 Schema..."
        if is_planning_mode
        else f"正在审计自有页面与 {len(competitor_items)} 个竞品页面的 TDK 与 Schema...",
    )

    async with httpx.AsyncClient(headers=headers, timeout=12.0, verify=False, trust_env=False) as direct_page_client, \
            httpx.AsyncClient(headers=headers, timeout=12.0, verify=False, trust_env=True) as proxy_page_client:
        page_sem = asyncio.Semaphore(6)

        async def bounded_audit(url: str, name: str, is_own: bool, source: str):
            async with page_sem:
                return await audit_page(direct_page_client, proxy_page_client, url, name, is_own=is_own, source=source)

        audit_coros = []
        if not is_planning_mode:
            own_domain = urllib.parse.urlparse(target_url).netloc or "自有站点"
            audit_coros.append(bounded_audit(target_url, f"自有站点 ({own_domain})", True, "own"))

        for comp in competitor_items:
            c_url = comp.get("url", "").strip()
            if c_url:
                c_name = comp.get("name") or urllib.parse.urlparse(c_url).netloc
                audit_coros.append(bounded_audit(c_url, c_name, False, comp.get("source", "manual")))

        fetched_audits = await asyncio.gather(*audit_coros) if audit_coros else []

    if is_planning_mode:
        own_page = {
            "name": "待建新页面（规划模式）",
            "is_own": 1,
            "source": "planning",
            "url": "",
            "http_status": "PLANNING",
            "title": "",
            "title_len": 0,
            "meta_keywords": "",
            "meta_description": "",
            "desc_len": 0,
            "h1": "",
            "h2_list": "",
            "h1_arr": [],
            "h2_arr": [],
            "h3_arr": [],
            "canonical": "",
            "hreflang_count": 0,
            "schemas": "",
            "body_len": 0,
            "body_text": "",
            "tech_score": 0,
        }
        comp_pages = list(fetched_audits)
        audits_full = [own_page] + comp_pages
    else:
        own_page = fetched_audits[0]
        comp_pages = list(fetched_audits[1:])
        audits_full = list(fetched_audits)

    zh_seeds, en_seeds = expand_seeds(core_keywords, lang_mode=lang_mode, depth=depth)
    tasks_spec: List[Tuple[str, str, str]] = []
    for s in zh_seeds:
        for eng in zh_engines:
            tasks_spec.append(("zh", eng, s))
    for s in en_seeds:
        for eng in en_engines:
            tasks_spec.append(("en", eng, s))

    report(
        28,
        f"已完成 {len(audits_full)} 个页面审计；启动 {len(zh_seeds)+len(en_seeds)} 组裂变词根 × 多引擎（共 {len(tasks_spec)} 次拉取）...",
    )

    kw_store: Dict[Tuple[str, str], Dict[str, Any]] = {}
    engine_hits: Dict[str, int] = defaultdict(int)

    async def execute_suggest_batch(batch: List[Tuple[str, str, str]], base_pct: int, span_pct: int):
        sem = asyncio.Semaphore(20)
        done = 0
        total = max(1, len(batch))
        async with httpx.AsyncClient(headers={"User-Agent": UA}, timeout=8.0, verify=False, trust_env=False) as direct_sug, \
                httpx.AsyncClient(headers={"User-Agent": UA}, timeout=8.0, verify=False, trust_env=True) as proxy_sug:
            async def run_one(lang: str, eng: str, seed: str):
                nonlocal done
                async with sem:
                    primary_c = direct_sug if eng in DIRECT_SUGGEST_ENGINES else proxy_sug
                    res = await fetch_suggest(primary_c, eng, seed)
                    if not res and eng not in DIRECT_SUGGEST_ENGINES:
                        # Retry once via direct if proxy dropped
                        res = await fetch_suggest(direct_sug, eng, seed)
                done += 1
                if done % max(1, total // 8) == 0 or done == total:
                    pct = base_pct + int(span_pct * done / total)
                    report(pct, f"多引擎下拉词采集中 ({done}/{total})，当前已累计 {len(kw_store)} 词...")
                return lang, eng, seed, res

            results = await asyncio.gather(*[run_one(l, e, s) for l, e, s in batch])

        for lang, eng, seed, suggestions in results:
            if suggestions:
                engine_hits[eng] += len(suggestions)
            for idx, kw in enumerate(suggestions, start=1):
                norm = kw.lower().strip()
                key = (lang, norm)
                if key not in kw_store:
                    kw_store[key] = {
                        "keyword": kw,
                        "lang": lang,
                        "engines": set(),
                        "seeds": set(),
                        "hits": 0,
                        "best_rank": 99,
                        "rank_sum": 0,
                    }
                e = kw_store[key]
                e["engines"].add(eng)
                e["seeds"].add(seed)
                e["hits"] += 1
                if idx < e["best_rank"]:
                    e["best_rank"] = idx
                e["rank_sum"] += idx

    await execute_suggest_batch(tasks_spec, 30, 42 if depth != "deep" else 30)

    # Level-2 recursive expansion in deep mode
    if depth == "deep" and kw_store:
        top_zh = sorted(
            [v for v in kw_store.values() if v["lang"] == "zh"],
            key=lambda x: (-len(x["engines"]), -x["hits"]),
        )[:25]
        top_en = sorted(
            [v for v in kw_store.values() if v["lang"] == "en"],
            key=lambda x: (-len(x["engines"]), -x["hits"]),
        )[:15]
        l2_batch: List[Tuple[str, str, str]] = []
        existing_seeds = set(zh_seeds + en_seeds)
        for item in top_zh:
            if item["keyword"] not in existing_seeds:
                for eng in zh_engines[:4]:
                    l2_batch.append(("zh", eng, item["keyword"]))
        for item in top_en:
            if item["keyword"] not in existing_seeds:
                for eng in en_engines[:2]:
                    l2_batch.append(("en", eng, item["keyword"]))
        if l2_batch:
            report(62, f"深度模式：启动二级递归扩词（{len(l2_batch)} 次请求）...")
            await execute_suggest_batch(l2_batch, 62, 16)

    report(80, f"采集完毕（原始去重 {len(kw_store)} 词），正在进行意图聚类与自有站覆盖度比对...")

    # Pre-index competitor blobs for fast matching
    comp_blobs = []
    for p in comp_pages:
        if p["http_status"] == "200":
            tdk_p = (
                p["title"] + " " + p["meta_keywords"] + " " + p["meta_description"] + " " + p["h1"]
            ).lower()
            comp_blobs.append((tdk_p, p["body_text"].lower()))

    # Relevance anchors extracted from core keywords (prevents generic 2-char noise like "免费短剧")
    zh_core_clean = [re.sub(r"\s+", "", ck.strip().lower()) for ck in core_keywords if is_chinese_text(ck)]
    en_core_token_sets = []
    for ck in core_keywords:
        c = ck.strip().lower()
        if not is_chinese_text(c):
            toks = [t for t in re.findall(r"[a-z0-9]{2,}", c) if t not in ("to", "in", "of", "ai", "on", "for", "from", "the")]
            if toks:
                en_core_token_sets.append(toks)

    def _is_relevant_kw(kw_low: str, lang: str) -> bool:
        if lang == "zh" and zh_core_clean:
            no_sp = kw_low.replace(" ", "")
            for core in zh_core_clean:
                if core in no_sp:
                    return True
                # For 4+ char Chinese cores (e.g. 短剧翻译, 视频去字幕), require >= 3 chars covered by matching bigrams
                if len(core) >= 4:
                    matched_pos = set()
                    for i in range(len(core) - 1):
                        bg = core[i : i + 2]
                        if bg in no_sp:
                            matched_pos.add(i)
                            matched_pos.add(i + 1)
                    if len(matched_pos) >= 3:
                        return True
            return False
        if lang == "en" and en_core_token_sets:
            for toks in en_core_token_sets:
                hits_t = sum(1 for t in toks if t in kw_low)
                need = 1 if len(toks) <= 1 else 2
                if hits_t >= need:
                    return True
            return False
        return True

    keyword_rows: List[Dict[str, Any]] = []
    for (_, _), e in kw_store.items():
        kw = e["keyword"]
        lang = e["lang"]
        low = kw.lower()

        if not _is_relevant_kw(low, lang):
            continue

        eng_count = len(e["engines"])
        hits = e["hits"]
        best_rank = e["best_rank"]
        avg_rank = round(e["rank_sum"] / max(hits, 1), 2)
        rank_bonus = max(0, 11 - best_rank) * 2.5
        heat_score = round(eng_count * 14 + min(hits, 20) * 2.5 + rank_bonus, 1)

        primary_intent, all_intents = classify_intent(kw)
        cov_status = check_coverage(kw, lang, own_page)

        comp_tdk_hits = 0
        comp_body_hits = 0
        for tdk_p, body_p in comp_blobs:
            if low in tdk_p:
                comp_tdk_hits += 1
                comp_body_hits += 1
            elif low in body_p:
                comp_body_hits += 1

        if cov_status == "完全缺失(Gap)" and heat_score >= 45:
            priority = "P0-高优补齐"
        elif cov_status in ("完全缺失(Gap)", "仅正文精确提及") and heat_score >= 30:
            priority = "P1-重点优化"
        elif cov_status == "完全缺失(Gap)":
            priority = "P2-长尾布局"
        else:
            priority = "已覆盖-巩固排名"

        keyword_rows.append(
            {
                "keyword": kw,
                "lang": lang,
                "heat_score": heat_score,
                "engines_count": eng_count,
                "seeds_count": len(e["seeds"]),
                "hits": hits,
                "best_rank": best_rank,
                "avg_rank": avg_rank,
                "engines": ",".join(sorted(e["engines"])),
                "primary_intent": primary_intent,
                "all_intents": all_intents,
                "coverage_status": cov_status,
                "comp_tdk_hits": comp_tdk_hits,
                "comp_body_hits": comp_body_hits,
                "priority": priority,
                "sample_seeds": " / ".join(sorted(e["seeds"])[:3]),
            }
        )

    # Sort ZH first (heat desc), then EN (heat desc)
    keyword_rows.sort(
        key=lambda r: (
            0 if r["lang"] == "zh" else 1,
            -r["heat_score"],
            -r["engines_count"],
            r["best_rank"],
        )
    )

    zh_rows = [r for r in keyword_rows if r["lang"] == "zh"]
    en_rows = [r for r in keyword_rows if r["lang"] == "en"]
    primary_rows = zh_rows if zh_rows else en_rows
    top50 = primary_rows[:50]
    top50_cov = sum(1 for r in top50 if "覆盖" in r["coverage_status"])
    top50_rate = round(top50_cov * 100.0 / max(1, len(top50)), 1)

    tdk_covered = sum(1 for r in keyword_rows if r["coverage_status"].startswith("TDK"))
    body_only = sum(1 for r in keyword_rows if "正文" in r["coverage_status"])
    p0_gaps = sum(1 for r in keyword_rows if r["priority"].startswith("P0"))
    p1_gaps = sum(1 for r in keyword_rows if r["priority"].startswith("P1"))
    intent_dist = dict(Counter(r["primary_intent"] for r in primary_rows))

    summary = {
        "is_planning_mode": is_planning_mode,
        "total_keywords": len(keyword_rows),
        "zh_keywords": len(zh_rows),
        "en_keywords": len(en_rows),
        "top50_cov_count": top50_cov,
        "top50_base": len(top50),
        "top50_cov_rate": top50_rate,
        "tdk_covered": tdk_covered,
        "body_only": body_only,
        "p0_gaps": p0_gaps,
        "p1_gaps": p1_gaps,
        "intent_dist": intent_dist,
        "engine_hits": dict(engine_hits),
        "pages_audited": len(comp_pages) if is_planning_mode else len(audits_full),
        "pages_ok": sum(1 for p in (comp_pages if is_planning_mode else audits_full) if p["http_status"] == "200"),
        "own_http_status": own_page["http_status"],
        "own_title": own_page["title"],
        "own_body_len": own_page["body_len"],
        "own_tech_score": own_page["tech_score"],
        "own_schemas": own_page["schemas"],
    }

    # Strip large body_text before saving audits to DB
    clean_audits = []
    for p in audits_full:
        clean_audits.append(
            {
                "name": p["name"],
                "is_own": p["is_own"],
                "source": p["source"],
                "url": p["url"],
                "http_status": p["http_status"],
                "title": p["title"],
                "title_len": p["title_len"],
                "meta_keywords": p["meta_keywords"],
                "meta_description": p["meta_description"],
                "desc_len": p["desc_len"],
                "h1": p["h1"],
                "h2_list": p["h2_list"],
                "canonical": p["canonical"],
                "hreflang_count": p["hreflang_count"],
                "schemas": p["schemas"],
                "body_len": p["body_len"],
                "tech_score": p["tech_score"],
            }
        )

    return summary, keyword_rows, clean_audits
