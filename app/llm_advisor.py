from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

import httpx

# Pre-configured LLM providers (all OpenAI-compatible)
LLM_PROVIDERS: List[Dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek（深度求索）",
        "base_url": "https://api.deepseek.com",
        "requires_key": True,
        "direct": True,
        "default_models": ["deepseek-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"],
        "key_placeholder": "sk-...",
        "doc_hint": "platform.deepseek.com",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "requires_key": True,
        "direct": False,
        "default_models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
        "key_placeholder": "sk-proj-...",
        "doc_hint": "platform.openai.com",
    },
    {
        "id": "gemini",
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "requires_key": True,
        "direct": False,
        "default_models": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
        "key_placeholder": "AIza...",
        "doc_hint": "aistudio.google.com",
    },
    {
        "id": "qwen",
        "name": "通义千问（阿里云百炼）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "requires_key": True,
        "direct": True,
        "default_models": ["qwen-plus", "qwen-turbo", "qwen-max", "qwen3-max"],
        "key_placeholder": "sk-...",
        "doc_hint": "bailian.console.aliyun.com",
    },
    {
        "id": "zhipu",
        "name": "智谱 GLM（BigModel）",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "requires_key": True,
        "direct": True,
        "default_models": ["glm-4-plus", "glm-4-air", "glm-4-flash"],
        "key_placeholder": "输入智谱 API Key",
        "doc_hint": "open.bigmodel.cn",
    },
    {
        "id": "moonshot",
        "name": "Moonshot / Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "requires_key": True,
        "direct": True,
        "default_models": ["moonshot-v1-8k", "moonshot-v1-32k", "kimi-k2-0711-preview"],
        "key_placeholder": "sk-...",
        "doc_hint": "platform.moonshot.cn",
    },
    {
        "id": "siliconflow",
        "name": "硅基流动（SiliconFlow）",
        "base_url": "https://api.siliconflow.cn/v1",
        "requires_key": True,
        "direct": True,
        "default_models": ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct", "Qwen/Qwen2.5-32B-Instruct"],
        "key_placeholder": "sk-...",
        "doc_hint": "cloud.siliconflow.cn",
    },
    {
        "id": "doubao",
        "name": "豆包（火山方舟 Ark）",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "requires_key": True,
        "direct": True,
        "default_models": ["doubao-1-5-pro-32k-250115", "doubao-1-5-lite-32k-250115"],
        "key_placeholder": "输入方舟 API Key（模型可填推理接入点 ep-...）",
        "doc_hint": "console.volcengine.com/ark",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter（聚合多模型）",
        "base_url": "https://openrouter.ai/api/v1",
        "requires_key": True,
        "direct": False,
        "default_models": ["google/gemini-2.5-flash", "openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet", "deepseek/deepseek-chat"],
        "key_placeholder": "sk-or-v1-...",
        "doc_hint": "openrouter.ai",
    },
    {
        "id": "ollama",
        "name": "本地 Ollama（免 Key）",
        "base_url": "http://127.0.0.1:11434/v1",
        "requires_key": False,
        "direct": True,
        "default_models": ["qwen2.5:7b", "deepseek-r1:8b", "llama3.1:8b"],
        "key_placeholder": "本地运行无需密钥（可留空）",
        "doc_hint": "localhost:11434",
    },
    {
        "id": "custom",
        "name": "自定义 OpenAI 兼容接口",
        "base_url": "",
        "requires_key": True,
        "direct": False,
        "default_models": [],
        "key_placeholder": "sk-...",
        "doc_hint": "自定义代理/中转站 URL",
    },
]

PROVIDER_MAP = {p["id"]: p for p in LLM_PROVIDERS}

# Filter out non-chat models (embeddings, audio, image, moderation) when fetching /models
NON_CHAT_RE = re.compile(
    r"(embedding|embed|whisper|tts|dall-e|moderation|davinci|babbage|realtime|transcribe|imagen|veo|rerank|flux|stable-diffusion|bge-|speech|audio)",
    re.I,
)


def resolve_base_url(provider: str, custom_base_url: str = "") -> str:
    p = PROVIDER_MAP.get((provider or "").lower().strip())
    if p and p["id"] != "custom" and p["base_url"]:
        return p["base_url"].rstrip("/")
    return (custom_base_url or "https://api.openai.com/v1").strip().rstrip("/")


def _prefer_direct(provider: str, base_url: str) -> bool:
    if "127.0.0.1" in base_url or "localhost" in base_url:
        return True
    p = PROVIDER_MAP.get((provider or "").lower().strip())
    return bool(p and p.get("direct"))


async def _smart_request(
    method: str,
    url: str,
    provider: str,
    base_url: str,
    timeout: float = 20.0,
    **kwargs,
) -> httpx.Response:
    """
    Domestic CN / local providers try direct (trust_env=False) first; overseas try proxy (trust_env=True) first.
    On ConnectError / TimeoutException, automatically fall back to the alternate transport once.
    """
    first_trust = not _prefer_direct(provider, base_url)
    order = [first_trust] if ("127.0.0.1" in base_url or "localhost" in base_url) else [first_trust, not first_trust]
    last_exc: Optional[Exception] = None
    for trust in order:
        try:
            async with httpx.AsyncClient(timeout=timeout, trust_env=trust) as client:
                return await client.request(method, url, **kwargs)
        except (httpx.ConnectError, httpx.TimeoutException, httpx.ProxyError) as e:
            last_exc = e
            continue
    raise last_exc  # type: ignore[misc]


async def fetch_provider_models(
    provider: str,
    api_key: str = "",
    custom_base_url: str = "",
) -> Dict[str, Any]:
    """
    Dynamically fetch available chat models from the provider's /models endpoint.
    Includes native fallbacks for Gemini and Ollama.
    """
    pid = (provider or "deepseek").lower().strip()
    spec = PROVIDER_MAP.get(pid, PROVIDER_MAP["custom"])
    base_url = resolve_base_url(pid, custom_base_url)
    key = (api_key or "").strip()

    if spec["requires_key"] and not key:
        return {
            "ok": False,
            "source": "preset",
            "models": spec["default_models"],
            "message": "请先输入 API Key，系统将自动拉取可用模型列表",
        }

    models: List[str] = []
    err_msg = ""

    try:
        headers: Dict[str, str] = {}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        # 1. Standard OpenAI-compatible GET /models
        r = await _smart_request("GET", f"{base_url}/models", pid, base_url, timeout=15.0, headers=headers)
        if r.status_code == 200:
            payload = r.json()
            raw_items = payload.get("data") or payload.get("models") or []
            for it in raw_items:
                mid = it.get("id") if isinstance(it, dict) else str(it)
                if not mid:
                    continue
                if mid.startswith("models/"):
                    mid = mid[len("models/"):]
                if not NON_CHAT_RE.search(mid):
                    models.append(mid)
        elif pid == "gemini" and key:
            # 2. Fallback to native Gemini list models API
            r2 = await _smart_request(
                "GET",
                "https://generativelanguage.googleapis.com/v1beta/models",
                pid,
                base_url,
                timeout=15.0,
                params={"key": key},
            )
            if r2.status_code == 200:
                for it in r2.json().get("models", []):
                    methods = it.get("supportedGenerationMethods", [])
                    if "generateContent" in methods:
                        name = (it.get("name") or "").replace("models/", "")
                        if name and not NON_CHAT_RE.search(name):
                            models.append(name)
            else:
                err_msg = f"HTTP {r2.status_code}: {r2.text[:100]}"
        elif pid == "ollama":
            # 3. Fallback to Ollama native /api/tags
            ollama_root = base_url.replace("/v1", "")
            r3 = await _smart_request("GET", f"{ollama_root}/api/tags", pid, base_url, timeout=10.0)
            if r3.status_code == 200:
                for it in r3.json().get("models", []):
                    if it.get("name"):
                        models.append(it["name"])
            else:
                err_msg = f"HTTP {r3.status_code}"
        else:
            try:
                j = r.json()
                detail = j.get("error", {}).get("message") if isinstance(j.get("error"), dict) else j.get("error") or j.get("message")
            except Exception:
                detail = r.text[:120]
            err_msg = f"HTTP {r.status_code}" + (f": {detail}" if detail else "")
    except Exception as e:
        err_msg = f"{type(e).__name__}: {str(e)[:100]}"

    # Deduplicate and put recommended defaults first if present
    deduped = list(dict.fromkeys(models))
    if deduped:
        defaults = spec.get("default_models", [])
        prioritized = [m for m in defaults if m in deduped]
        rest = sorted([m for m in deduped if m not in prioritized])
        final_models = (prioritized + rest)[:120]
        return {
            "ok": True,
            "source": "live",
            "models": final_models,
            "count": len(final_models),
            "message": f"已自动拉取 {len(final_models)} 个可用模型",
        }

    # If live fetch failed or returned empty (e.g. some Ark/Zhipu accounts restrict /models)
    fallback_models = spec.get("default_models", [])
    return {
        "ok": False,
        "source": "fallback",
        "models": fallback_models,
        "count": len(fallback_models),
        "message": f"自动拉取失败（{err_msg or '接口未返回模型列表'}），已展示推荐预设模型，可手填或检查密钥",
    }


def build_faq_jsonld(faq_items: List[Dict[str, str]]) -> str:
    obj = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": item.get("question", ""),
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": item.get("answer", ""),
                },
            }
            for item in faq_items
            if item.get("question") and item.get("answer")
        ],
    }
    return (
        '<script type="application/ld+json">\n'
        + json.dumps(obj, ensure_ascii=False, indent=2)
        + "\n</script>"
    )


def generate_rule_based_advice(
    target_url: str,
    core_keywords: List[str],
    own_audit: Dict[str, Any],
    keywords: List[Dict[str, Any]],
    comp_audits: List[Dict[str, Any]],
) -> Dict[str, Any]:
    zh_gaps = [k for k in keywords if k["lang"] == "zh" and k["coverage_status"] == "完全缺失(Gap)"]
    gaps = zh_gaps if zh_gaps else [k for k in keywords if k["coverage_status"] == "完全缺失(Gap)"]

    top_gaps = [k["keyword"] for k in gaps[:12]]
    howto_gaps = [k["keyword"] for k in gaps if k["primary_intent"] == "问答/教程意图"][:5]
    tool_gaps = [k["keyword"] for k in gaps if k["primary_intent"] in ("工具选型/商业转化", "免费/在线诉求")][:6]
    scene_gaps = [k["keyword"] for k in gaps if k["primary_intent"] in ("垂直场景/出海B端", "特定语种/双语")][:6]

    main_core = core_keywords[0] if core_keywords else (top_gaps[0] if top_gaps else "在线工具")
    brand = own_audit.get("title", "").split("-")[-1].strip()
    if len(brand) > 10 or not brand:
        brand = "品牌官网"

    t_parts = [p for p in [tool_gaps[0] if tool_gaps else main_core, "免费在线" + main_core] if p]
    suggested_title = f"{t_parts[0]}｜{top_gaps[1] if len(top_gaps) > 1 else 'AI智能处理工具'} - {brand}"
    suggested_keywords = ",".join(list(dict.fromkeys(core_keywords + top_gaps[:10])))
    suggested_desc = (
        f"提供专业免费的{main_core}在线工具，全面覆盖{'、'.join(top_gaps[:4])}等高频需求，"
        f"免安装网页即用，支持批量高效处理与高质量导出。"
    )
    suggested_h1 = f"AI 免费在线{main_core}工具"

    faq_items = []
    for q in howto_gaps[:4]:
        q_clean = q if q.endswith(("？", "?")) else f"{q}？"
        faq_items.append(
            {
                "question": q_clean,
                "answer": f"打开本页面上传您的文件，系统将通过 AI 自动完成「{main_core}」全流程处理，无需下载客户端，几步即可导出高清成品。",
            }
        )
    if len(faq_items) < 4:
        faq_items.append(
            {
                "question": f"{main_core}工具可以免费在线使用吗？",
                "answer": "可以，网页端免安装即开即用，注册即可体验免费额度，同时支持批量处理与高画质导出。",
            }
        )

    is_planning = not (target_url or "").strip()
    quick_wins = []
    if is_planning:
        quick_wins.append(f"【新页面规划】建议为「{main_core}」搭建独立 SSR 专题落地页（如 `/home/video/short-drama/`），上线即带 Canonical 与 FAQPage + HowTo Schema。")
        quick_wins.append(f"页面首屏与正文优先自然布局 Top 核心词：{', '.join(top_gaps[:6])}，正文体量建议 3,000+ 字。")
        quick_wins.append("建议页面包含：场景案例对比区、三步操作流程、支持语种/格式清单、高频问答 FAQ 及批量/API 入口。")
    else:
        if own_audit.get("title_len", 0) == 0:
            quick_wins.append("严重：自有页面未能抓取到有效 Title，请检查是否需要开启 SSR 或排查访问限制。")
        if not own_audit.get("canonical"):
            quick_wins.append("建议补充 `<link rel=\"canonical\">` 标签，避免带参数 URL 分散权重。")
        if "FAQPage" not in (own_audit.get("schemas") or ""):
            quick_wins.append("当前页面缺少 `FAQPage` 结构化数据，建议直接复制下方生成的 JSON-LD 植入 `<head>`。")
        if own_audit.get("body_len", 0) < 2500:
            quick_wins.append(f"当前正文约 {own_audit.get('body_len', 0)} 字符，低于高排名竞品均值，建议扩充对比表、使用步骤与 FAQ 至 3,000+ 字。")
        if top_gaps:
            quick_wins.append(f"高热缺口词（如 {', '.join(top_gaps[:4])}）尚未进入 TDK 与 H 标签，建议优先补齐。")

    content_plan = []
    for kw in (howto_gaps[:2] + scene_gaps[:2] + tool_gaps[:2])[:5]:
        content_plan.append(
            {
                "title": f"《{kw}完整指南：实测对比与免费在线高效方案》",
                "target_keyword": kw,
                "page_type": "教程截流文 / 专题落地页",
                "reason": "全网下拉高热词且当前自有站完全缺失，适合快速撬动长尾自然流量并导流至工具页。",
            }
        )

    return {
        "mode": "rule_based",
        "model": "内置规则引擎（在设置页配置大模型密钥后可升级为 AI 深度改写）",
        "tdk_rewrite": {
            "current_title": own_audit.get("title", ""),
            "suggested_title": suggested_title,
            "current_keywords": own_audit.get("meta_keywords", ""),
            "suggested_keywords": suggested_keywords,
            "current_description": own_audit.get("meta_description", ""),
            "suggested_description": suggested_desc,
            "current_h1": own_audit.get("h1", ""),
            "suggested_h1": suggested_h1,
            "reasons": f"基于全网高热缺口词（{', '.join(top_gaps[:5])}）自动重构核心词前置结构，弥补自有页核心词错位。",
        },
        "faq_items": faq_items,
        "faq_jsonld": build_faq_jsonld(faq_items),
        "content_plan": content_plan,
        "quick_wins": quick_wins,
    }


async def generate_llm_advice(
    base_url: str,
    api_key: str,
    model: str,
    target_url: str,
    core_keywords: List[str],
    own_audit: Dict[str, Any],
    keywords: List[Dict[str, Any]],
    comp_audits: List[Dict[str, Any]],
    provider: str = "deepseek",
) -> Dict[str, Any]:
    spec = PROVIDER_MAP.get((provider or "").lower().strip(), PROVIDER_MAP["custom"])
    key = (api_key or "").strip()
    resolved_url = resolve_base_url(provider, base_url)
    model = (model or (spec["default_models"][0] if spec["default_models"] else "gpt-4o-mini")).strip()

    fallback = generate_rule_based_advice(target_url, core_keywords, own_audit, keywords, comp_audits)
    if spec["requires_key"] and not key:
        return fallback

    p0_gaps = [k for k in keywords if k["coverage_status"] == "完全缺失(Gap)"][:30]
    howto_gaps = [k["keyword"] for k in keywords if k["primary_intent"] == "问答/教程意图" and k["coverage_status"] == "完全缺失(Gap)"][:12]
    comp_samples = [
        {"name": c["name"], "title": c["title"], "keywords": c["meta_keywords"][:120], "h1": c["h1"]}
        for c in comp_audits
        if c.get("http_status") == "200" and not c.get("is_own")
    ][:6]

    is_planning = not (target_url or "").strip()
    page_block = (
        f"【新页面规划模式（目标落地页尚未上线）】\n"
        f"- 即将新建的专题页核心目标词: {', '.join(core_keywords)}\n"
        f"- 请直接从零为这个新落地页设计最具竞争力的 TDK、H1、首屏卖点、FAQ JSON-LD 和页面板块规划。"
        if is_planning
        else (
            f"【目标页面现状】\n"
            f"- URL: {target_url}\n"
            f"- 核心目标词: {', '.join(core_keywords)}\n"
            f"- 当前 Title ({own_audit.get('title_len', 0)}字): {own_audit.get('title', '')}\n"
            f"- 当前 Meta Keywords: {own_audit.get('meta_keywords', '')}\n"
            f"- 当前 Meta Description ({own_audit.get('desc_len', 0)}字): {own_audit.get('meta_description', '')}\n"
            f"- 当前 H1: {own_audit.get('h1', '')}\n"
            f"- 当前 Schema: {own_audit.get('schemas', '无')} | 正文字符数: {own_audit.get('body_len', 0)} | 技术分: {own_audit.get('tech_score', 0)}/100"
        )
    )

    prompt = f"""你是资深中文与出海 SEO 增长专家。请基于以下真实爬取数据，为目标落地页输出可直接落地的 SEO 优化 JSON 方案。

{page_block}

【全网高热缺失词 Top 25（当前页面未覆盖）】
{json.dumps([{"kw": k["keyword"], "heat": k["heat_score"], "intent": k["primary_intent"]} for k in p0_gaps[:25]], ensure_ascii=False)}

【高频问答缺口词】
{', '.join(howto_gaps)}

【头部竞品 TDK 参考】
{json.dumps(comp_samples, ensure_ascii=False)}

请严格只返回一个合法的 JSON 对象（不要 Markdown 代码块包裹或多余解释；文案中的引号请统一使用中文「」或“”，切勿在字符串值中使用未转义的英文双引号"），字段结构如下：
{{
  "tdk_rewrite": {{
    "suggested_title": "核心大词前置、含高转化修饰词、品牌词后置，28-36字",
    "suggested_keywords": "10-15个逗号分隔的高热精准词",
    "suggested_description": "80-130字，自然融入3-5个P0缺口词与转化卖点",
    "suggested_h1": "与Title互补不完全重复的H1",
    "reasons": "简明扼要说明相对原TDK的核心改动与预期收益"
  }},
  "faq_items": [
    {{"question": "基于高频问答缺口词的自然问句", "answer": "60-120字专业回答，自然包含关键词"}}
  ],
  "content_plan": [
    {{"title": "可直接发布的SEO专题页或博客文章标题", "target_keyword": "核心截流词", "page_type": "专题落地页/对比评测文/教程截流文", "reason": "简短说明流量机会"}}
  ],
  "quick_wins": ["4-5条按优先级排列的页面技术与内容整改动作"]
}}"""

    def _parse_llm_json(raw_text: str) -> Dict[str, Any]:
        # 1. Strip <think>...</think> blocks emitted by reasoning models
        txt = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.S | re.I).strip()
        # 2. Strip markdown code fences
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.I)
        txt = re.sub(r"\s*```$", "", txt)
        m = re.search(r"\{.*\}", txt, re.S)
        if not m:
            raise ValueError("LLM 未返回有效 JSON 结构")
        cand = m.group(0)
        # 3. Direct parse (strict=False allows raw newlines inside strings)
        try:
            return json.loads(cand, strict=False)
        except json.JSONDecodeError:
            # 4. Repair trailing commas before } or ] and retry
            repaired = re.sub(r",\s*([}\]])", r"\1", cand)
            return json.loads(repaired, strict=False)

    try:
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        base_payload: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": "你是一个严谨的SEO专家，严格只输出单个合法JSON对象，使用中文引号「」避免英文双引号转义错误。"},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.3,
            "max_tokens": 4096,
        }
        if (provider or "").lower().strip() == "deepseek":
            # DeepSeek V4/Flash enables thinking by default, which can consume max_tokens before emitting JSON
            base_payload["thinking"] = {"type": "disabled"}

        # Enable native JSON Mode first (supported by DeepSeek, OpenAI, Gemini, Qwen, Moonshot, Zhipu)
        r = await _smart_request(
            "POST",
            f"{resolved_url}/chat/completions",
            provider,
            resolved_url,
            timeout=90.0,
            headers=headers,
            json={**base_payload, "response_format": {"type": "json_object"}},
        )
        # If a custom/older provider rejects response_format or thinking with 400/422, retry clean payload
        if r.status_code in (400, 422):
            clean_payload = {k: v for k, v in base_payload.items() if k != "thinking"}
            r = await _smart_request(
                "POST",
                f"{resolved_url}/chat/completions",
                provider,
                resolved_url,
                timeout=90.0,
                headers=headers,
                json=clean_payload,
            )
        r.raise_for_status()
        data = r.json()
        content = (data["choices"][0]["message"].get("content") or "").strip()
        parsed = _parse_llm_json(content)
        tdk = parsed.get("tdk_rewrite", {})
        faq_items = parsed.get("faq_items", []) or fallback["faq_items"]
        return {
            "mode": "llm",
            "model": f"{spec['name']} / {model}",
            "tdk_rewrite": {
                "current_title": own_audit.get("title", ""),
                "suggested_title": tdk.get("suggested_title") or fallback["tdk_rewrite"]["suggested_title"],
                "current_keywords": own_audit.get("meta_keywords", ""),
                "suggested_keywords": tdk.get("suggested_keywords") or fallback["tdk_rewrite"]["suggested_keywords"],
                "current_description": own_audit.get("meta_description", ""),
                "suggested_description": tdk.get("suggested_description") or fallback["tdk_rewrite"]["suggested_description"],
                "current_h1": own_audit.get("h1", ""),
                "suggested_h1": tdk.get("suggested_h1") or fallback["tdk_rewrite"]["suggested_h1"],
                "reasons": tdk.get("reasons") or fallback["tdk_rewrite"]["reasons"],
            },
            "faq_items": faq_items,
            "faq_jsonld": build_faq_jsonld(faq_items),
            "content_plan": parsed.get("content_plan") or fallback["content_plan"],
            "quick_wins": parsed.get("quick_wins") or fallback["quick_wins"],
        }
    except Exception as e:
        fallback["llm_error"] = f"{type(e).__name__}: {str(e)[:150]}"
        return fallback


async def test_llm_connection(
    provider: str,
    api_key: str,
    model: str,
    base_url: str = "",
) -> Dict[str, Any]:
    spec = PROVIDER_MAP.get((provider or "").lower().strip(), PROVIDER_MAP["custom"])
    key = (api_key or "").strip()
    if spec["requires_key"] and not key:
        return {"ok": False, "message": "请先填写 API Key"}
    resolved_url = resolve_base_url(provider, base_url)
    if not model.strip():
        return {"ok": False, "message": "请先选择或填写模型名称"}

    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        test_payload: Dict[str, Any] = {
            "model": model.strip(),
            "messages": [{"role": "user", "content": "回复OK即可"}],
            "max_tokens": 32,
        }
        if (provider or "").lower().strip() == "deepseek":
            test_payload["thinking"] = {"type": "disabled"}
        r = await _smart_request(
            "POST",
            f"{resolved_url}/chat/completions",
            provider,
            resolved_url,
            timeout=25.0,
            headers=headers,
            json=test_payload,
        )
        if r.status_code >= 400:
            try:
                j = r.json()
                msg = j.get("error", {}).get("message") if isinstance(j.get("error"), dict) else str(j)
            except Exception:
                msg = r.text[:120]
            return {"ok": False, "message": f"HTTP {r.status_code}：{msg[:120]}"}
        data = r.json()
        reply = data["choices"][0]["message"]["content"].strip()
        return {"ok": True, "message": f"连接成功（{model}）！模型回复：{reply[:40]}"}
    except Exception as e:
        return {"ok": False, "message": f"连接失败：{type(e).__name__} {str(e)[:120]}"}
