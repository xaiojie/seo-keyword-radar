from __future__ import annotations

import asyncio
import json
import re
import urllib.parse
from collections import Counter, defaultdict
from html import unescape
from typing import Any, Callable, Coroutine, Dict, List, Optional, Set, Tuple

import httpx

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

STATIC_EXT_RE = re.compile(
    r"\.(css|js|mjs|png|jpe?g|gif|svg|ico|webp|woff2?|ttf|eot|mp4|mp3|wav|pdf|zip|rar|tar|gz|apk|exe|dmg|xml|txt|json)(\?|$)",
    re.I,
)
PAGINATION_RE = re.compile(r"/page\d+\.html?$", re.I)

BRAND_NOISE_SET = {
    "翻译云",
    "翻译云专业评测",
    "翻译云官网",
    "fanyiyun",
    "fanyiyun.com",
    "首页",
    "home",
    "index",
}

CORE_VIDEO_SLUGS = {
    "",
    "remove-subtitle",
    "ai-dub",
    "subtitle-translate",
    "vocal-remove",
    "dubbing",
    "translate",
}
CORE_DOC_SLUGS = {"", "pdf", "batch", "contract", "excel", "ocr", "paper", "word", "ppt"}
CONVERT_SLUGS = {
    "wordconvert",
    "wordtopdf",
    "pdftoword",
    "ppttopdf",
    "pdftoppt",
    "imagetopdf",
    "convert",
}
API_SLUGS = {"openai", "open", "api", "openapi", "developer", "developers", "api-docs"}
BRAND_HOME_SLUGS = {"", "home", "new-user", "plugin", "expert", "about", "price", "pricing", "vip"}

SOLUTION_SUB_MAP = {
    "ai-short-drama": "短剧出海",
    "creator": "内容创作者",
    "ecommerce": "跨境电商",
    "gaming": "游戏本地化",
    "training": "企业培训/教育",
}

LANG_HINT_RE = re.compile(
    r"(英语|英文|日语|日文|韩语|韩文|法语|德语|俄语|西班牙语|西语|阿拉伯语|泰语|越南语|印尼语|葡萄牙语|意大利语|"
    r"粤语|繁体|藏语|维吾尔|蒙古语|马来语|土耳其语|波兰语|荷兰语|乌克兰语|印地语|希伯来|波斯语|缅甸语|老挝语|"
    r"柬埔寨|希腊语|瑞典语|挪威语|丹麦语|芬兰语|捷克语|匈牙利语|罗马尼亚语|保加利亚语|塞尔维亚|克罗地亚|"
    r"斯洛伐克|斯洛文尼亚|爱沙尼亚|拉脱维亚|立陶宛|冰岛语|格鲁吉亚|亚美尼亚|哈萨克|乌兹别克|塔吉克|吉尔吉斯|"
    r"阿塞拜疆|孟加拉|乌尔都|尼泊尔|僧伽罗|泰米尔|泰卢固|马拉地|古吉拉特|旁遮普|斯瓦希里|阿姆哈拉|豪萨|约鲁巴|"
    r"中译|译中|互译|翻译成|译英文|译日文|译韩文|小语种|多语种|多语言)",
    re.I,
)
FEATURE_HINT_RE = re.compile(
    r"(翻译器|去字幕|擦除|去水印|配音|人声分离|字幕提取|字幕翻译|双语字幕|保持排版|无损|扫描版|OCR|批量|"
    r"转PDF|PDF转|Word转|PPT转|图片转|格式转换|压缩|合并|拆分|插件|API|TTS|语音合成|文字转语音|接口|SDK|"
    r"开放平台|开发者文档|免费在线|在线免费|无痕|一键|识图|拍照|"
    r"语音识别|录音转文字|实时语音|同声传译|网页翻译|jpg翻译|png翻译|jpeg翻译|DOCX|XLSX|PPTX|双语对照)",
    re.I,
)
SCENARIO_HINT_RE = re.compile(
    r"(短剧|出海|跨境|电商|外贸|方案|游戏|漫剧|本地化|合同|论文|文献|科研|学术|医疗|法律|专利|金融|财报|"
    r"音色克隆|字幕样式|抖音|小红书|独立站|视频号|企业|私有化|术语库|B站|油管|TikTok|YouTube|创作者|培训|"
    r"开发者|服务端调用|接口接入|开放生态)",
    re.I,
)
HOWTO_HINT_RE = re.compile(
    r"(教程|如何|怎么|怎样|修复|错位|超时|评测|对比|避坑|指南|攻略|方法|步骤|原理|解析|实测|体验|能否|"
    r"为什么|哪个好用|推荐|推荐榜|排行榜|常见问题|FAQ|技巧|乱码|失败|解决)",
    re.I,
)
GENERIC_NOISE_SET = {
    "免费",
    "在线",
    "免费在线",
    "在线免费",
    "保持排版",
    "保持原始排版",
    "支持2gb大文件",
    "支持200多种语言互译",
    "地道口音",
    "2026实测",
    "这是真实体验",
    "精准还原排版",
    "翻译",
    "词典",
    "ai助手",
}


def normalize_site_url(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return "https://www.fanyiyun.com/"
    if not s.startswith(("http://", "https://")):
        s = "https://" + s
    parsed = urllib.parse.urlparse(s)
    return f"{parsed.scheme}://{parsed.netloc}/"


def canonicalize_url(url: str) -> str:
    p = urllib.parse.urlparse(url.strip())
    path = p.path or "/"
    # Strip fragment & tracking query params
    return urllib.parse.urlunparse((p.scheme.lower(), p.netloc.lower(), path, "", "", ""))


def clean_html_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_meta_content(html: str, name: str) -> str:
    for m in re.finditer(r"<meta\b[^>]+>", html, re.I):
        tag = m.group(0)
        if re.search(rf'\bname\s*=\s*["\']{re.escape(name)}["\']', tag, re.I):
            cm = re.search(r'\bcontent\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', tag, re.I)
            if cm:
                val = cm.group(1) if cm.group(1) is not None else (cm.group(2) or "")
                return unescape(val).strip()
    return ""


def parse_page_seo(url: str, status: int, html: str) -> Dict[str, Any]:
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title = clean_html_text(title_m.group(1)) if title_m else ""
    meta_kw = extract_meta_content(html, "keywords")
    meta_desc = extract_meta_content(html, "description")

    h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
    h1 = clean_html_text(h1_m.group(1)) if h1_m else ""

    h2s = [clean_html_text(x) for x in re.findall(r"<h2[^>]*>(.*?)</h2>", html, re.I | re.S)]
    h2s = [x for x in h2s if x and len(x) <= 80][:8]

    canon_m = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']', html, re.I)
    if not canon_m:
        canon_m = re.search(r'<link[^>]+href=["\']([^"\']+)["\'][^>]+rel=["\']canonical["\']', html, re.I)
    canonical = canon_m.group(1).strip() if canon_m else ""

    schemas: List[str] = []
    for raw_ld in re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.I | re.S,
    ):
        try:
            obj = json.loads(raw_ld.strip())
            items = obj if isinstance(obj, list) else [obj]
            for it in items:
                if isinstance(it, dict):
                    t = it.get("@type")
                    if isinstance(t, list):
                        schemas.extend(str(x) for x in t)
                    elif t:
                        schemas.append(str(t))
        except Exception:
            pass
    schemas = sorted(set(schemas))

    path = urllib.parse.urlparse(url).path or "/"
    category, sub_category = classify_page(path, title, meta_kw, h1)

    issues: List[str] = []
    if status != 200:
        issues.append(f"HTTP {status}")
    else:
        if not title:
            issues.append("缺Title")
        elif len(title) < 8:
            issues.append("Title过短")
        if not meta_kw:
            issues.append("缺Meta关键词")
        if not meta_desc:
            issues.append("缺Description")
        if not h1:
            issues.append("缺H1")
        if not canonical:
            issues.append("缺Canonical")
        if category == "API开放平台与开发者文档" and meta_kw:
            low_mk = meta_kw.lower()
            if not any(tok in low_mk for tok in ("api", "tts", "语音合成", "接口", "开发者", "开放平台", "sdk")):
                issues.append("Meta关键词与API业务不匹配")
            if "百度翻译" in meta_kw:
                issues.append("Meta含竞品词(百度翻译)")

    return {
        "url": url,
        "path": path,
        "http_status": str(status),
        "category": category,
        "sub_category": sub_category,
        "title": title,
        "meta_keywords": meta_kw,
        "meta_description": meta_desc,
        "h1": h1,
        "h2_list": " | ".join(h2s),
        "canonical": canonical,
        "schemas": ", ".join(schemas),
        "issues": issues,
    }


def classify_page(path: str, title: str, meta_kw: str, h1: str) -> Tuple[str, str]:
    p = (path or "/").strip()
    parts = [x for x in p.split("/") if x]
    low_parts = [x.lower() for x in parts]

    if not parts:
        return "首页与品牌总览", "主站首页"

    p0 = low_parts[0]
    p1 = low_parts[1] if len(low_parts) > 1 else ""
    p2 = low_parts[2] if len(low_parts) > 2 else ""

    # 1. Solutions
    if p0 == "solutions":
        sub = SOLUTION_SUB_MAP.get(p1, p1 or "行业方案总览")
        return "行业解决方案", sub

    # 2. SEO Articles / Reviews
    if p0 == "html":
        if not p1:
            return "SEO评测与教程文章", "专栏首页"
        if "howto" in p1:
            return "SEO评测与教程文章", "操作教程(HowTo)"
        if "doc" in p1:
            return "SEO评测与教程文章", "文档评测/解析"
        return "SEO评测与教程文章", "专题文章"

    # 3. /translation/* landing pages
    if p0 == "translation":
        if p1 in ("audio-video", "video"):
            return "视频翻译与AI视频", "视频翻译落地页"
        if p1 in ("document", "pdf"):
            return "文档与PDF翻译", "PDF/文档落地页"
        if p1 == "picture":
            return "图片与图文翻译", "图片翻译落地页"
        if p1 in ("text", "audio", "voice"):
            return "文本与音频语音翻译", f"{p1}落地页"
        if p1 == "convert":
            return "格式转换工具", "转换工具落地页"
        return "首页与品牌总览", "翻译频道落地页"

    # 4. /home/* core routes
    if p0 in API_SLUGS:
        return "API开放平台与开发者文档", "API开发者文档"
    if p0 == "home":
        if p1 in API_SLUGS:
            sub_api = "API开发者文档 / TTS语音合成接口" if p1 == "openai" else "API开发者文档"
            return "API开放平台与开发者文档", sub_api
        if not p1 or p1 in BRAND_HOME_SLUGS:
            sub_map = {
                "": "主站工作台",
                "plugin": "浏览器插件",
                "expert": "人工/专家翻译",
            }
            return "首页与品牌总览", sub_map.get(p1, "产品入口")
        if p1 in ("video", "avstudio"):
            if p1 == "avstudio" or p2 in CORE_VIDEO_SLUGS:
                sub_map = {
                    "": "视频翻译主入口",
                    "remove-subtitle": "视频去字幕/去水印",
                    "ai-dub": "AI视频配音",
                    "subtitle-translate": "视频字幕翻译",
                    "vocal-remove": "人声/背景音分离",
                }
                return "视频翻译与AI视频", sub_map.get(p2, "核心视频工具")
            return "视频翻译与AI视频", "多语种视频翻译"
        if p1 == "document":
            if p2 == "pdf" and len(low_parts) >= 4:
                return "文档与PDF翻译", "多语种PDF翻译"
            if p2 in CORE_DOC_SLUGS:
                sub_map = {
                    "": "文档翻译主入口",
                    "pdf": "PDF翻译主入口",
                    "batch": "批量文档翻译",
                    "contract": "合同文档翻译",
                    "excel": "Excel表格翻译",
                    "ocr": "扫描件OCR翻译",
                    "paper": "学术论文翻译",
                }
                return "文档与PDF翻译", sub_map.get(p2, "核心文档工具")
            return "文档与PDF翻译", "文档细分专题"
        if p1 == "picture":
            return "图片与图文翻译", "图片/拍照翻译"
        if p1 in ("text", "audio", "voice"):
            sub_map = {"text": "在线文本翻译", "audio": "音频翻译", "voice": "语音翻译"}
            return "文本与音频语音翻译", sub_map.get(p1, "文本/音频翻译")
        if p1 in CONVERT_SLUGS:
            return "格式转换工具", "Office/PDF互转"
        # Remaining /home/<lang>/ pages (e.g. zh2jp, en, ara, zang, de2zh)
        if re.match(r"^[a-z]{2,5}(2[a-z]{2,5}|-[a-z]{2,4})?$", p1):
            return "多语种/小语种互译", "多语种文本/通用专页"

    if p0 in BRAND_HOME_SLUGS:
        return "首页与品牌总览", "引导/活动页"

    # Generic semantic fallback (also works for non-fanyiyun websites)
    text_blob = f"{title} {meta_kw} {h1}"
    if "开发者文档" in text_blob or "开放接口" in text_blob or "api" in title.lower():
        return "API开放平台与开发者文档", "通用识别"
    if "视频" in text_blob or "字幕" in text_blob or "配音" in text_blob:
        return "视频翻译与AI视频", "通用识别"
    if "pdf" in text_blob.lower() or "文档" in text_blob or "word" in text_blob.lower():
        return "文档与PDF翻译", "通用识别"
    if "图片" in text_blob or "ocr" in text_blob.lower():
        return "图片与图文翻译", "通用识别"
    if "教程" in text_blob or "评测" in text_blob or "指南" in text_blob:
        return "SEO评测与教程文章", "通用识别"
    return "其他页面", f"/{p0}" if p0 else "未分类"


def _clean_kw_piece(s: str) -> str:
    k = unescape(s or "").strip()
    k = re.sub(r"^[\s\-_\|｜•·,，、;；:：!！?？]+|[\s\-_\|｜•·,，、;；:：!！?？]+$", "", k)
    k = re.sub(r"\s+", " ", k)
    return k


def _is_valid_kw(k: str) -> bool:
    if not k or len(k) < 2 or len(k) > 42:
        return False
    low = k.lower()
    if low in BRAND_NOISE_SET:
        return False
    if re.match(r"^第\s*\d+\s*页$", k):
        return False
    if re.match(r"^https?://", low):
        return False
    return True


def extract_keywords_from_page(page: Dict[str, Any]) -> List[Tuple[str, str]]:
    """
    Returns list of (keyword, source_tag) extracted from a single page.
    source_tag in ('meta_kw', 'title', 'h1').
    """
    found: List[Tuple[str, str]] = []
    seen_local: Set[Tuple[str, str]] = set()

    def add(kw: str, src: str) -> None:
        c = _clean_kw_piece(kw)
        if not _is_valid_kw(c):
            return
        # Drop trailing brand suffix like " - 翻译云" or "_翻译云"
        c = re.sub(r"[\s_\-\|｜]+(翻译云专业评测|翻译云)$", "", c).strip()
        c = re.sub(r"^(翻译云)[\s_\-\|｜]+", "", c).strip()
        if not _is_valid_kw(c):
            return
        key = (c.lower(), src)
        if key not in seen_local:
            seen_local.add(key)
            found.append((c, src))

    # 1. Meta Keywords (highest fidelity)
    if page.get("meta_keywords"):
        for part in re.split(r"[,，、;；\|｜]+", page["meta_keywords"]):
            add(part, "meta_kw")

    # 2. Title segments
    title = page.get("title") or ""
    if title:
        # Remove brand suffix first
        t_clean = re.sub(r"\s*[-_\|｜—]\s*(翻译云专业评测|翻译云)\s*$", "", title).strip()
        t_clean = re.sub(r"^翻译云\s*[-_\|｜—]\s*", "", t_clean).strip()
        # Split on typical SEO title delimiters
        parts = re.split(r"[_\-\|｜—，,]+", t_clean)
        if len(parts) == 1 and len(t_clean) <= 36:
            add(t_clean, "title")
        else:
            for part in parts:
                add(part, "title")

    # 3. H1 (concise headline or segmented)
    h1 = page.get("h1") or ""
    if h1:
        h1_clean = re.sub(r"^翻译云\s*[-_\|｜—]\s*", "", h1).strip()
        if len(h1_clean) <= 28:
            add(h1_clean, "h1")
        else:
            for part in re.split(r"[—–\|｜，,_]+", h1_clean):
                if len(part.strip()) <= 28:
                    add(part, "h1")

    return found


def classify_keyword_priority(
    kw: str,
    category: str,
    sources: Set[str],
    pages: List[Dict[str, str]],
) -> str:
    """
    6+1 SEO Keyword Taxonomy (beginner-friendly & actionable):
      1. 品牌词         - Contains brand name (e.g., 翻译云)
      2. 核心大词       - Short high-volume head terms (e.g., 在线翻译, PDF翻译, 视频翻译)
      3. 业务功能词     - High-conversion tool/feature terms (e.g., PDF翻译保持排版, 无痕去字幕)
      4. 场景/行业词    - Vertical B2B / scenario terms (e.g., 短剧出海翻译配音, 外贸合同翻译)
      5. 语种长尾词     - Language / language-pair long-tail terms (e.g., PDF翻译成英语, 日语视频翻译)
      6. 问答/教程词    - How-to / troubleshooting / review terms (e.g., 排版错位修复教程, 避坑指南)
      7. 泛用/待清理词  - Overly generic modifiers or cross-page stuffed noise (e.g., 免费, 支持2GB大文件)
    """
    low = kw.strip().lower()
    page_count = len(pages)

    # 7. Generic / stuffed / non-standalone noise terms
    if low in GENERIC_NOISE_SET or page_count >= 20 or len(kw.strip()) <= 2:
        if low not in ("翻译云", "pdf翻译", "ai翻译"):
            return "泛用/待清理词"

    # 1. Brand terms
    if "翻译云" in kw or "fanyiyun" in low:
        return "品牌词"

    # 6. How-to / Tutorial / Q&A terms
    if HOWTO_HINT_RE.search(kw) or (category == "SEO评测与教程文章" and len(kw) >= 10):
        return "问答/教程词"

    # 4. Scenario / Industry terms
    if category == "行业解决方案" or SCENARIO_HINT_RE.search(kw):
        return "场景/行业词"

    # 5. Language / Language-pair long-tail terms
    if LANG_HINT_RE.search(kw):
        return "语种长尾词"

    # 2. Core Head Terms (concise category-level head terms on core landing pages)
    paths = [p.get("path", "") for p in pages]
    is_core_page = any(
        p in (
            "/", "/home/", "/home/video/", "/home/document/", "/home/document/pdf/",
            "/home/picture/", "/home/text/", "/home/audio/",
            "/translation/pdf/", "/translation/document/", "/translation/audio-video/",
        )
        for p in paths
    )
    if is_core_page and len(kw) <= 7 and not FEATURE_HINT_RE.search(kw):
        return "核心大词"

    # 3. Business / Functional conversion terms
    if FEATURE_HINT_RE.search(kw) or len(kw) <= 12:
        if len(kw) <= 6 and "meta_kw" in sources and not FEATURE_HINT_RE.search(kw):
            return "核心大词"
        return "业务功能词"

    return "问答/教程词" if ("?" in kw or "？" in kw) else "业务功能词"


def classify_keyword_status(sources: Set[str], page_count: int) -> str:
    if page_count >= 15:
        return "疑似重复/泛用"
    if "meta_kw" not in sources:
        return "仅标题/H1未填Meta"
    return "已布局"


async def _fetch_text(client: httpx.AsyncClient, url: str) -> Tuple[int, str]:
    try:
        r = await client.get(url)
        # Try utf-8 first, fallback to r.text
        try:
            text = r.content.decode("utf-8")
        except UnicodeDecodeError:
            text = r.text
        return r.status_code, text
    except Exception:
        return 0, ""


async def discover_site_urls(
    client: httpx.AsyncClient,
    site_url: str,
    max_pages: int = 1200,
    skip_pagination: bool = True,
) -> Dict[str, Any]:
    base = normalize_site_url(site_url)
    host = urllib.parse.urlparse(base).netloc.lower()

    sitemap_candidates: List[str] = []
    # 1. Check robots.txt
    st_rob, rob_txt = await _fetch_text(client, urllib.parse.urljoin(base, "/robots.txt"))
    if st_rob == 200 and rob_txt:
        for m in re.finditer(r"(?im)^\s*Sitemap:\s*(\S+)", rob_txt):
            sm_u = m.group(1).strip()
            if sm_u not in sitemap_candidates:
                sitemap_candidates.append(sm_u)
    for fallback_sm in ("/sitemaps.xml", "/sitemap.xml"):
        u = urllib.parse.urljoin(base, fallback_sm)
        if u not in sitemap_candidates:
            sitemap_candidates.append(u)

    discovered: List[str] = []
    seen: Set[str] = set()
    sitemap_raw_count = 0
    sitemap_dup_count = 0
    skipped_pagination = 0
    sitemaps_used: List[str] = []

    def add_url(raw_u: str, from_sitemap: bool = False) -> None:
        nonlocal sitemap_dup_count, skipped_pagination
        if not raw_u:
            return
        full = urllib.parse.urljoin(base, raw_u.strip())
        parsed = urllib.parse.urlparse(full)
        if parsed.netloc.lower() != host:
            return
        if STATIC_EXT_RE.search(parsed.path):
            return
        if skip_pagination and PAGINATION_RE.search(parsed.path):
            skipped_pagination += 1
            return
        clean = canonicalize_url(full)
        if clean in seen:
            if from_sitemap:
                sitemap_dup_count += 1
            return
        seen.add(clean)
        discovered.append(clean)

    # Always include root homepage first
    add_url(base)

    # 2. Parse sitemaps (supports nested sitemapindex)
    visited_sitemaps: Set[str] = set()
    queue_sm = list(sitemap_candidates)
    while queue_sm:
        sm_url = queue_sm.pop(0)
        if sm_url in visited_sitemaps:
            continue
        visited_sitemaps.add(sm_url)
        st, xml_text = await _fetch_text(client, sm_url)
        if st != 200 or "<loc>" not in xml_text.lower():
            continue
        sitemaps_used.append(sm_url)
        locs = [unescape(x.strip()) for x in re.findall(r"<loc>(.*?)</loc>", xml_text, re.I | re.S)]
        if "<sitemapindex" in xml_text.lower():
            for child in locs:
                if child not in visited_sitemaps:
                    queue_sm.append(child)
        else:
            sitemap_raw_count += len(locs)
            for loc in locs:
                add_url(loc, from_sitemap=True)

    # 3. Also crawl homepage & key nav links (catches pages omitted from sitemap)
    st_home, home_html = await _fetch_text(client, base)
    if st_home == 200 and home_html:
        for href in re.findall(r'href\s*=\s*["\']([^"\'#]+)["\']', home_html, re.I):
            if href.startswith(("mailto:", "javascript:", "tel:")):
                continue
            add_url(href, from_sitemap=False)

    # 4. If site has no sitemap and few homepage links, do 1 extra hop BFS
    if not sitemaps_used and len(discovered) < 60:
        seed_batch = list(discovered[1:25])
        sem = asyncio.Semaphore(8)

        async def _crawl_links(u: str) -> List[str]:
            async with sem:
                st, html = await _fetch_text(client, u)
                if st == 200 and html:
                    return re.findall(r'href\s*=\s*["\']([^"\'#]+)["\']', html, re.I)
                return []

        extra_lists = await asyncio.gather(*[_crawl_links(u) for u in seed_batch])
        for hrefs in extra_lists:
            for href in hrefs:
                if href.startswith(("mailto:", "javascript:", "tel:")):
                    continue
                add_url(href, from_sitemap=False)

    # Prioritize core functional pages before deep pagination/articles if capping
    def _sort_key(u: str) -> Tuple[int, str]:
        path = urllib.parse.urlparse(u).path or "/"
        if path in ("/", "/home/"):
            return (0, path)
        if path.startswith("/solutions/"):
            return (1, path)
        if path.startswith("/translation/"):
            return (2, path)
        if path.startswith("/home/") and path.count("/") <= 3:
            return (3, path)
        if path.startswith("/home/"):
            return (4, path)
        if path.startswith("/html/"):
            return (5, path)
        return (6, path)

    discovered.sort(key=_sort_key)
    final_urls = discovered[:max_pages]

    return {
        "site_url": base,
        "domain": host,
        "urls": final_urls,
        "sitemaps_used": sitemaps_used,
        "sitemap_raw_count": sitemap_raw_count,
        "sitemap_dup_count": sitemap_dup_count,
        "skipped_pagination": skipped_pagination,
    }


async def run_full_site_scan(
    site_url: str,
    max_pages: int = 1200,
    progress_cb: Optional[Callable[[int, str], Coroutine[Any, Any, None]]] = None,
) -> Dict[str, Any]:
    async def emit(pct: int, msg: str) -> None:
        if progress_cb:
            await progress_cb(pct, msg)

    base = normalize_site_url(site_url)
    await emit(4, f"正在解析 {base} 的 robots.txt、Sitemap 与导航链接...")

    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    # Direct connection first (avoids local proxy issues on domestic domains like fanyiyun.com)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(15.0, connect=8.0),
        follow_redirects=True,
        headers=headers,
        trust_env=False,
        limits=httpx.Limits(max_connections=24, max_keepalive_connections=16),
    ) as client:
        disc = await discover_site_urls(client, base, max_pages=max_pages, skip_pagination=True)
        urls = disc["urls"]
        total_urls = len(urls)
        await emit(
            12,
            f"共发现 {total_urls} 个有效页面（Sitemap 原始 {disc['sitemap_raw_count']} 条，去重 {disc['sitemap_dup_count']} 条，跳过分页 {disc['skipped_pagination']} 条），开始并发抓取 TDK...",
        )

        sem = asyncio.Semaphore(16)
        scanned = 0
        pages: List[Dict[str, Any]] = []
        lock = asyncio.Lock()

        async def scan_one(u: str) -> Dict[str, Any]:
            nonlocal scanned
            async with sem:
                st, html = await _fetch_text(client, u)
                row = parse_page_seo(u, st, html if st == 200 else "")
            async with lock:
                scanned += 1
                if scanned % 35 == 0 or scanned == total_urls:
                    pct = 12 + int((scanned / max(1, total_urls)) * 73)
                    await emit(pct, f"正在扫描全站页面 TDK 与关键词：{scanned}/{total_urls}...")
            return row

        pages = await asyncio.gather(*[scan_one(u) for u in urls])

    await emit(88, "全站页面抓取完成，正在提取、去重并归类所有 SEO 关键词...")

    # Detect duplicate Titles across 200 pages
    title_counter = Counter(p["title"] for p in pages if p["http_status"] == "200" and p["title"])
    for p in pages:
        if p["http_status"] == "200" and p["title"] and title_counter[p["title"]] >= 3:
            p["issues"].append(f"Title与{title_counter[p['title']]}页重复")

    # Aggregate keywords across all 200 pages
    kw_agg: Dict[str, Dict[str, Any]] = {}
    for p in pages:
        if p["http_status"] != "200":
            p["keywords_count"] = 0
            continue
        extracted = extract_keywords_from_page(p)
        p["keywords_count"] = len({k.lower() for k, _ in extracted})
        for kw, src in extracted:
            norm = kw.lower()
            if norm not in kw_agg:
                kw_agg[norm] = {
                    "display_counter": Counter(),
                    "cat_counter": Counter(),
                    "sub_counter": Counter(),
                    "sources": set(),
                    "pages_map": {},
                }
            rec = kw_agg[norm]
            rec["display_counter"][kw] += 1
            rec["cat_counter"][p["category"]] += 1
            rec["sub_counter"][p["sub_category"]] += 1
            rec["sources"].add(src)
            if p["url"] not in rec["pages_map"]:
                rec["pages_map"][p["url"]] = {
                    "url": p["url"],
                    "path": p["path"],
                    "title": p["title"][:60],
                    "category": p["category"],
                    "sources": [src],
                }
            elif src not in rec["pages_map"][p["url"]]["sources"]:
                rec["pages_map"][p["url"]]["sources"].append(src)

    # Build final categorized keyword rows
    # Category priority tie-breaker: prefer specific business categories over generic fallback
    cat_priority_bonus = {
        "首页与品牌总览": 0.4,
        "API开放平台与开发者文档": 1.15,
        "视频翻译与AI视频": 1.0,
        "文档与PDF翻译": 1.0,
        "图片与图文翻译": 1.0,
        "文本与音频语音翻译": 1.0,
        "格式转换工具": 1.0,
        "行业解决方案": 1.1,
        "多语种/小语种互译": 0.8,
        "SEO评测与教程文章": 0.6,
        "其他页面": 0.2,
    }

    keywords_out: List[Dict[str, Any]] = []
    for norm, rec in kw_agg.items():
        display_kw = rec["display_counter"].most_common(1)[0][0]
        # Pick primary category
        best_cat = max(
            rec["cat_counter"].items(),
            key=lambda kv: (kv[1], cat_priority_bonus.get(kv[0], 0.5)),
        )[0]
        best_sub = rec["sub_counter"].most_common(1)[0][0]
        page_entries = list(rec["pages_map"].values())
        page_count = len(page_entries)
        sources_set: Set[str] = rec["sources"]
        source_order = [s for s in ("meta_kw", "title", "h1") if s in sources_set]
        priority = classify_keyword_priority(display_kw, best_cat, sources_set, page_entries)
        status = classify_keyword_status(sources_set, page_count)

        keywords_out.append(
            {
                "keyword": display_kw,
                "category": best_cat,
                "sub_category": best_sub,
                "sources": ",".join(source_order),
                "page_count": page_count,
                "sample_urls_json": json.dumps(page_entries[:25], ensure_ascii=False),
                "priority": priority,
                "status": status,
                "notes": "",
                "is_manual": 0,
            }
        )

    # Sort keywords: 核心大词 -> 业务功能词 -> 场景/行业词 -> 品牌词 -> 语种长尾词 -> 问答/教程词 -> 泛用/待清理词
    prio_rank = {
        "核心大词": 0,
        "业务功能词": 1,
        "场景/行业词": 2,
        "品牌词": 3,
        "语种长尾词": 4,
        "问答/教程词": 5,
        "泛用/待清理词": 6,
    }
    keywords_out.sort(
        key=lambda x: (
            prio_rank.get(x["priority"], 9),
            0 if "meta_kw" in x["sources"] else 1,
            -x["page_count"],
            len(x["keyword"]),
            x["keyword"],
        )
    )

    # Category statistics
    page_cat_counts = Counter(p["category"] for p in pages)
    page_issue_counts = Counter()
    ok_pages = 0
    pages_with_issues = 0
    for p in pages:
        if p["http_status"] == "200":
            ok_pages += 1
        if p["issues"]:
            pages_with_issues += 1
            for iss in p["issues"]:
                key_iss = "Title重复" if iss.startswith("Title与") else ("非200死链" if iss.startswith("HTTP ") else iss)
                page_issue_counts[key_iss] += 1

    kw_cat_counts = Counter(k["category"] for k in keywords_out)
    kw_prio_counts = Counter(k["priority"] for k in keywords_out)
    kw_status_counts = Counter(k["status"] for k in keywords_out)

    all_cats = sorted(
        set(list(page_cat_counts.keys()) + list(kw_cat_counts.keys())),
        key=lambda c: (-kw_cat_counts.get(c, 0), -page_cat_counts.get(c, 0)),
    )
    category_stats = [
        {
            "category": c,
            "keyword_count": kw_cat_counts.get(c, 0),
            "page_count": page_cat_counts.get(c, 0),
            "pct": round(kw_cat_counts.get(c, 0) / max(1, len(keywords_out)) * 100, 1),
        }
        for c in all_cats
    ]

    summary = {
        "site_url": disc["site_url"],
        "domain": disc["domain"],
        "sitemaps_used": disc["sitemaps_used"],
        "sitemap_raw_count": disc["sitemap_raw_count"],
        "sitemap_dup_count": disc["sitemap_dup_count"],
        "skipped_pagination": disc["skipped_pagination"],
        "total_urls": len(urls),
        "scanned_pages": len(pages),
        "ok_pages": ok_pages,
        "error_pages": len(pages) - ok_pages,
        "pages_with_issues": pages_with_issues,
        "total_keywords": len(keywords_out),
        "category_count": len(all_cats),
        "priority_counts": dict(kw_prio_counts),
        "status_counts": dict(kw_status_counts),
        "issue_counts": dict(page_issue_counts),
    }

    pages_db = [
        {
            "url": p["url"],
            "path": p["path"],
            "http_status": p["http_status"],
            "category": p["category"],
            "sub_category": p["sub_category"],
            "title": p["title"],
            "meta_keywords": p["meta_keywords"],
            "meta_description": p["meta_description"],
            "h1": p["h1"],
            "h2_list": p["h2_list"],
            "canonical": p["canonical"],
            "schemas": p["schemas"],
            "keywords_count": p.get("keywords_count", 0),
            "issues_json": json.dumps(p["issues"], ensure_ascii=False),
        }
        for p in pages
    ]

    await emit(96, f"归类完成：共 {len(keywords_out)} 个去重 SEO 关键词，{len(all_cats)} 个业务分类，正在入库...")

    return {
        "summary": summary,
        "category_stats": category_stats,
        "pages": pages_db,
        "keywords": keywords_out,
    }
