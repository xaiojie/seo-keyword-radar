from __future__ import annotations

import asyncio
import json
import os
import urllib.parse
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, category_optimizer, db, excel_exporter, llm_advisor, runner, serp, site_scanner

# Fix httpx URL parser crash on macOS when NO_PROXY contains unbracketed IPv6 "::1"
for _env_k in ("NO_PROXY", "no_proxy"):
    _val = os.environ.get(_env_k)
    if _val and "::1" in _val:
        _parts = [p.strip() for p in _val.split(",") if p.strip() and not p.strip().startswith("::")]
        os.environ[_env_k] = ",".join(_parts)

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    runner.start_scheduler()
    try:
        yield
    finally:
        runner.stop_scheduler()


app = FastAPI(title="SEO Keyword Radar", version="1.0.0", lifespan=lifespan)


PUBLIC_PATHS = {
    "/login",
    "/api/health",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/me",
    "/favicon.ico",
}


@app.middleware("http")
async def auth_and_cache_middleware(request: Request, call_next):
    path = request.url.path
    if path not in PUBLIC_PATHS:
        token = auth.get_request_token(request)
        user = db.get_session_user(token) if token else None
        if not user:
            if path.startswith("/api/"):
                return JSONResponse(
                    {"detail": "登录状态已失效，请重新登录", "code": "UNAUTHORIZED"},
                    status_code=401,
                )
            return RedirectResponse("/login", status_code=302)
        request.state.user = user

    resp = await call_next(request)
    if path in ("/", "/login") or path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
    return resp


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ---------------- Pydantic Models ----------------
class LoginReq(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)
    remember: bool = Field(default=True)


class ChangePasswordReq(BaseModel):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)
class TaskCreateReq(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    target_url: str = Field(default="")
    core_keywords: List[str] = Field(..., min_items=1)
    competitor_urls: List[str] = Field(default_factory=list)
    lang_mode: str = Field(default="both")       # zh | en | both
    depth: str = Field(default="standard")       # fast | standard | deep
    auto_serp: bool = Field(default=False)
    auto_llm: bool = Field(default=True)


class MonitorCreateReq(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    target_url: str = Field(default="")
    core_keywords: List[str] = Field(..., min_items=1)
    competitor_urls: List[str] = Field(default_factory=list)
    lang_mode: str = Field(default="both")
    depth: str = Field(default="standard")
    auto_serp: bool = Field(default=False)
    auto_llm: bool = Field(default=True)
    interval_hours: int = Field(default=168, ge=1, le=720)
    enabled: bool = Field(default=True)
    run_immediately: bool = Field(default=False)


class MonitorPatchReq(BaseModel):
    enabled: Optional[bool] = None
    interval_hours: Optional[int] = Field(default=None, ge=1, le=720)
    depth: Optional[str] = None
    auto_serp: Optional[bool] = None
    auto_llm: Optional[bool] = None


class SettingsUpdateReq(BaseModel):
    serp_provider: Optional[str] = None
    serp_api_key: Optional[str] = None
    serp_key_bocha: Optional[str] = None
    serp_key_serper: Optional[str] = None
    serp_key_serpapi: Optional[str] = None
    serp_key_tavily: Optional[str] = None
    serp_max_competitors: Optional[str] = None
    llm_enabled: Optional[str] = None
    llm_provider: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_model: Optional[str] = None
    default_engines_zh: Optional[str] = None
    default_engines_en: Optional[str] = None


class TestSerpReq(BaseModel):
    provider: str
    api_key: str = ""
    bocha_key: str = ""
    serper_key: str = ""


class FetchModelsReq(BaseModel):
    provider: str
    api_key: str = ""
    base_url: str = ""


class TestLlmReq(BaseModel):
    provider: str = "deepseek"
    base_url: str = ""
    api_key: str = ""
    model: str = ""


class ToMonitorReq(BaseModel):
    interval_hours: int = Field(default=168, ge=1, le=720)


class SiteScanCreateReq(BaseModel):
    site_url: str = Field(default="https://www.fanyiyun.com/")
    max_pages: int = Field(default=1200, ge=10, le=3000)


class SiteKeywordCreateReq(BaseModel):
    keyword: str = Field(..., min_length=1, max_length=80)
    category: str = Field(default="首页与品牌总览")
    sub_category: str = Field(default="手动归类")
    priority: str = Field(default="核心大词")
    status: str = Field(default="规划待上线")
    notes: str = Field(default="")
    target_url: str = Field(default="")


class SiteKeywordPatchReq(BaseModel):
    keyword: Optional[str] = None
    category: Optional[str] = None
    sub_category: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


class SiteKeywordBatchReq(BaseModel):
    ids: List[int] = Field(..., min_items=1)
    action: str = Field(default="update")  # update | delete
    category: Optional[str] = None
    sub_category: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None


class CategoryOptimizeReq(BaseModel):
    category: str = Field(..., min_length=1, max_length=80)
    fetch_market_hot: bool = Field(default=True)


class ApplyCategoryAddsReq(BaseModel):
    category: str = Field(..., min_length=1, max_length=80)
    items: List[Dict[str, Any]] = Field(..., min_items=1)


# ---------------- Routes ----------------
@app.get("/login")
async def login_page(request: Request):
    token = auth.get_request_token(request)
    if token and db.get_session_user(token):
        return RedirectResponse("/", status_code=302)
    return FileResponse(os.path.join(STATIC_DIR, "login.html"))


@app.post("/api/auth/login")
async def api_login(req: LoginReq, request: Request):
    ip = auth.get_client_ip(request)
    allowed, wait_sec = auth.check_rate_limit(ip)
    if not allowed:
        raise HTTPException(429, f"尝试次数过多，请 {wait_sec} 秒后再试")

    user = db.get_user(req.username)
    if not user or not user.get("enabled") or not auth.verify_password(req.password, user["password_hash"]):
        auth.record_login_failure(ip)
        raise HTTPException(401, "账号或密码错误")

    auth.clear_login_failures(ip)
    ttl = auth.SESSION_TTL_REMEMBER if req.remember else auth.SESSION_TTL_SHORT
    token = auth.generate_session_token()
    db.create_session(token, user["username"], ttl_seconds=ttl)

    resp = JSONResponse({"ok": True, "username": user["username"], "role": user["role"]})
    resp.set_cookie(
        key=auth.SESSION_COOKIE_NAME,
        value=token,
        max_age=ttl if req.remember else None,
        httponly=True,
        samesite="lax",
        secure=auth.is_secure_request(request),
        path="/",
    )
    return resp


@app.post("/api/auth/logout")
async def api_logout(request: Request):
    token = auth.get_request_token(request)
    if token:
        db.delete_session(token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(key=auth.SESSION_COOKIE_NAME, path="/")
    return resp


@app.get("/api/auth/me")
async def api_auth_me(request: Request):
    token = auth.get_request_token(request)
    user = db.get_session_user(token) if token else None
    if not user:
        return {"authenticated": False}
    return {"authenticated": True, "username": user["username"], "role": user["role"]}


@app.post("/api/auth/change-password")
async def api_change_password(req: ChangePasswordReq, request: Request):
    token = auth.get_request_token(request)
    sess = db.get_session_user(token) if token else None
    if not sess:
        raise HTTPException(401, "请先登录")
    user = db.get_user(sess["username"])
    if not user or not auth.verify_password(req.old_password, user["password_hash"]):
        raise HTTPException(400, "原密码不正确")
    new_hash = auth.hash_password(req.new_password)
    db.update_user_password(user["username"], new_hash)
    db.delete_user_sessions(user["username"], keep_token=token)
    return {"ok": True, "message": "密码已修改"}


@app.get("/")
async def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/health")
async def health():
    return {"ok": True, "service": "SEO Keyword Radar"}


# --- Settings ---
@app.get("/api/llm/providers")
async def api_llm_providers():
    return {"items": llm_advisor.LLM_PROVIDERS}


@app.get("/api/settings")
async def api_get_settings():
    return db.get_settings()


@app.put("/api/settings")
async def api_put_settings(req: SettingsUpdateReq):
    updates = {k: v for k, v in req.dict().items() if v is not None}
    provider = updates.get("llm_provider")
    if provider and provider != "custom":
        updates["llm_base_url"] = llm_advisor.resolve_base_url(provider, updates.get("llm_base_url", ""))
    return db.update_settings(updates)


@app.post("/api/settings/test-serp")
async def api_test_serp(req: TestSerpReq):
    s = db.get_settings()
    extra = {
        "bocha": req.bocha_key or s.get("serp_key_bocha", ""),
        "serper": req.serper_key or s.get("serp_key_serper", ""),
    }
    key = req.api_key or serp.get_provider_key(s, req.provider)
    return await serp.test_serp_connection(req.provider, key, extra_keys=extra)


@app.post("/api/settings/fetch-models")
async def api_fetch_models(req: FetchModelsReq):
    return await llm_advisor.fetch_provider_models(
        provider=req.provider,
        api_key=req.api_key,
        custom_base_url=req.base_url,
    )


@app.post("/api/settings/test-llm")
async def api_test_llm(req: TestLlmReq):
    return await llm_advisor.test_llm_connection(
        provider=req.provider,
        api_key=req.api_key,
        model=req.model,
        base_url=req.base_url,
    )


# --- Tasks ---
@app.get("/api/tasks")
async def api_list_tasks(limit: int = Query(default=40, ge=1, le=200)):
    return {"items": db.list_tasks(limit=limit)}


@app.post("/api/tasks")
async def api_create_task(req: TaskCreateReq):
    clean_kws = [k.strip() for k in req.core_keywords if k.strip()]
    if not clean_kws:
        raise HTTPException(400, "至少需要填写 1 个核心关键词")
    clean_comps = [u.strip() for u in req.competitor_urls if u.strip()]
    task_id = db.create_task(
        name=req.name.strip(),
        target_url=req.target_url.strip(),
        core_keywords=clean_kws,
        competitor_urls=clean_comps,
        lang_mode=req.lang_mode,
        depth=req.depth,
        auto_serp=req.auto_serp,
        auto_llm=req.auto_llm,
    )
    runner.schedule_task_background(task_id)
    return db.get_task(task_id)


@app.get("/api/tasks/compare")
async def api_compare_tasks(old_id: int, new_id: int):
    if not db.get_task(old_id) or not db.get_task(new_id):
        raise HTTPException(404, "对比任务不存在")
    return db.compare_two_tasks(old_id, new_id)


@app.get("/api/tasks/{task_id}")
async def api_get_task(task_id: int):
    t = db.get_task(task_id)
    if not t:
        raise HTTPException(404, "任务不存在")
    return t


@app.delete("/api/tasks/{task_id}")
async def api_delete_task(task_id: int):
    ok = db.delete_task(task_id)
    if not ok:
        raise HTTPException(404, "任务不存在")
    return {"ok": True}


@app.get("/api/tasks/{task_id}/stream")
async def api_stream_task(task_id: int):
    t = db.get_task(task_id)
    if not t:
        raise HTTPException(404, "任务不存在")

    async def event_gen():
        init_payload = {
            "task_id": task_id,
            "status": t["status"],
            "progress": t["progress"],
            "message": t["progress_msg"],
        }
        yield f"data: {json.dumps(init_payload, ensure_ascii=False)}\n\n"
        if t["status"] in ("completed", "failed"):
            return

        q = runner.subscribe(task_id)
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
                    if msg.get("status") in ("completed", "failed"):
                        break
                except asyncio.TimeoutError:
                    cur = db.get_task(task_id)
                    if not cur:
                        break
                    hb = {
                        "task_id": task_id,
                        "status": cur["status"],
                        "progress": cur["progress"],
                        "message": cur["progress_msg"],
                    }
                    yield f"data: {json.dumps(hb, ensure_ascii=False)}\n\n"
                    if cur["status"] in ("completed", "failed"):
                        break
        finally:
            runner.unsubscribe(task_id, q)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.get("/api/tasks/{task_id}/keywords")
async def api_task_keywords(
    task_id: int,
    lang: str = "all",
    coverage: str = "all",
    priority: str = "all",
    intent: str = "all",
    search: str = "",
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
):
    if not db.get_task(task_id):
        raise HTTPException(404, "任务不存在")
    return db.get_task_keywords(
        task_id=task_id,
        lang=lang,
        coverage=coverage,
        priority=priority,
        intent=intent,
        search=search,
        limit=limit,
        offset=offset,
    )


@app.get("/api/tasks/{task_id}/audits")
async def api_task_audits(task_id: int):
    if not db.get_task(task_id):
        raise HTTPException(404, "任务不存在")
    return {"items": db.get_task_audits(task_id)}


@app.post("/api/tasks/{task_id}/rerun")
async def api_rerun_task(task_id: int):
    old = db.get_task(task_id)
    if not old:
        raise HTTPException(404, "原任务不存在")
    base_name = old["name"].replace("[复测] ", "").strip()
    new_id = db.create_task(
        name=f"[复测] {base_name}",
        target_url=old["target_url"],
        core_keywords=old["core_keywords"],
        competitor_urls=old["competitor_urls"],
        lang_mode=old["lang_mode"],
        depth=old["depth"],
        auto_serp=old["auto_serp"],
        auto_llm=old["auto_llm"],
        monitor_id=old.get("monitor_id"),
    )
    runner.schedule_task_background(new_id)
    return db.get_task(new_id)


@app.post("/api/tasks/{task_id}/to-monitor")
async def api_task_to_monitor(task_id: int, req: ToMonitorReq):
    t = db.get_task(task_id)
    if not t:
        raise HTTPException(404, "任务不存在")
    m = db.create_monitor(
        name=t["name"].replace("[定时复测] ", "").replace("[复测] ", "").strip(),
        target_url=t["target_url"],
        core_keywords=t["core_keywords"],
        competitor_urls=t["competitor_urls"],
        lang_mode=t["lang_mode"],
        depth=t["depth"],
        auto_serp=t["auto_serp"],
        auto_llm=t["auto_llm"],
        interval_hours=req.interval_hours,
        enabled=True,
    )
    # Link this existing completed task as the baseline run of the newly created monitor
    with db.get_conn() as conn:
        conn.execute("UPDATE tasks SET monitor_id=? WHERE id=?", (m["id"], task_id))
        conn.execute("UPDATE monitors SET last_run_at=? WHERE id=?", (t.get("completed_at") or db.now_str(), m["id"]))
    runner.sync_monitor_job(m)
    return {"ok": True, "monitor": db.get_monitor(m["id"])}


@app.post("/api/tasks/{task_id}/regenerate-advice")
async def api_regen_advice(task_id: int):
    task = db.get_task(task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    audits = db.get_task_audits(task_id)
    keywords = db.get_all_task_keywords(task_id)
    own_audit = audits[0] if audits else {}
    settings = db.get_settings()

    llm_provider = settings.get("llm_provider", "deepseek")
    llm_ready = (
        settings.get("llm_enabled") == "true"
        and (bool(settings.get("llm_api_key", "").strip()) or llm_provider == "ollama")
    )
    if llm_ready:
        advice = await llm_advisor.generate_llm_advice(
            base_url=settings.get("llm_base_url", ""),
            api_key=settings.get("llm_api_key", ""),
            model=settings.get("llm_model", ""),
            target_url=task["target_url"],
            core_keywords=task["core_keywords"],
            own_audit=own_audit,
            keywords=keywords,
            comp_audits=audits[1:],
            provider=llm_provider,
        )
    else:
        advice = llm_advisor.generate_rule_based_advice(
            target_url=task["target_url"],
            core_keywords=task["core_keywords"],
            own_audit=own_audit,
            keywords=keywords,
            comp_audits=audits[1:],
        )
    db.update_task_advice(task_id, advice)
    return advice


@app.get("/api/tasks/{task_id}/export/excel")
async def api_export_excel(task_id: int):
    task = db.get_task(task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    if task["status"] != "completed":
        raise HTTPException(400, "任务尚未完成，暂无法导出 Excel")
    keywords = db.get_all_task_keywords(task_id)
    audits = db.get_task_audits(task_id)
    data = excel_exporter.build_task_excel_bytes(task, keywords, audits)
    fname = f"SEO对比分析_{task['name']}_#{task_id}.xlsx"
    encoded = urllib.parse.quote(fname)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@app.post("/api/site-scans/{scan_id}/reclassify-types")
async def api_reclassify_site_types(scan_id: int):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    scan = db.reclassify_site_scan_keyword_types(scan_id, site_scanner.classify_keyword_priority)
    return {"ok": True, "scan": scan}


@app.get("/api/site-scans/{scan_id}/optimizations")
async def api_list_site_optimizations(scan_id: int):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    return {"items": db.list_site_category_optimizations(scan_id)}


@app.get("/api/site-scans/{scan_id}/optimize")
async def api_get_site_optimization(scan_id: int, category: str = Query(..., min_length=1)):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    rec = db.get_site_category_optimization(scan_id, category)
    return {"exists": bool(rec), "item": rec}


@app.post("/api/site-scans/{scan_id}/optimize")
async def api_generate_site_optimization(scan_id: int, req: CategoryOptimizeReq):
    scan = db.get_site_scan(scan_id)
    if not scan:
        raise HTTPException(404, "全站扫描记录不存在")
    cat = req.category.strip()
    kws = db.get_site_keywords(scan_id=scan_id, category=cat, limit=5000, offset=0)["items"]
    pages = db.get_site_pages(scan_id=scan_id, category=cat, limit=2000, offset=0)["items"]
    if not kws and not pages:
        raise HTTPException(400, f"分类「{cat}」暂无关键词或页面数据")

    settings = db.get_settings()
    report = await category_optimizer.generate_category_optimization(
        scan=scan,
        category=cat,
        keywords=kws,
        pages=pages,
        settings=settings,
        fetch_market_hot=req.fetch_market_hot,
    )
    saved = db.save_site_category_optimization(scan_id, cat, report)
    return {"ok": True, "item": saved}


@app.post("/api/site-scans/{scan_id}/optimize/apply-adds")
async def api_apply_optimization_adds(scan_id: int, req: ApplyCategoryAddsReq):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    existing = {
        (k["keyword"] or "").strip().lower()
        for k in db.get_site_keywords(scan_id=scan_id, category=req.category, limit=5000, offset=0)["items"]
    }
    added = 0
    for it in req.items:
        kw = str(it.get("keyword") or "").strip()
        if not kw or kw.lower() in existing:
            continue
        db.add_manual_site_keyword(
            scan_id=scan_id,
            keyword=kw,
            category=req.category,
            sub_category=str(it.get("placement") or "AI建议补齐"),
            priority=str(it.get("keyword_type") or "业务功能词"),
            status="规划待上线",
            notes=str(it.get("reason") or "AI一键建议补齐")[:120],
            target_url=str(it.get("recommended_url") or ""),
        )
        existing.add(kw.lower())
        added += 1
    return {"ok": True, "added": added, "scan": db.get_site_scan(scan_id)}


@app.get("/api/site-scans/{scan_id}/optimize/export/excel")
async def api_export_category_opt_excel(scan_id: int, category: str = Query(..., min_length=1)):
    scan = db.get_site_scan(scan_id)
    if not scan:
        raise HTTPException(404, "全站扫描记录不存在")
    rec = db.get_site_category_optimization(scan_id, category)
    if not rec:
        raise HTTPException(404, f"尚未为分类「{category}」生成优化建议")
    data = excel_exporter.build_category_optimization_excel_bytes(scan, rec)
    fname = f"SEO分类优化改版单_{category}_#{scan_id}.xlsx"
    encoded = urllib.parse.quote(fname)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


# --- Monitors ---
@app.get("/api/monitors")
async def api_list_monitors():
    return {"items": db.list_monitors()}


@app.post("/api/monitors")
async def api_create_monitor(req: MonitorCreateReq):
    clean_kws = [k.strip() for k in req.core_keywords if k.strip()]
    if not clean_kws:
        raise HTTPException(400, "至少需要填写 1 个核心关键词")
    clean_comps = [u.strip() for u in req.competitor_urls if u.strip()]
    m = db.create_monitor(
        name=req.name.strip(),
        target_url=req.target_url.strip(),
        core_keywords=clean_kws,
        competitor_urls=clean_comps,
        lang_mode=req.lang_mode,
        depth=req.depth,
        auto_serp=req.auto_serp,
        auto_llm=req.auto_llm,
        interval_hours=req.interval_hours,
        enabled=req.enabled,
    )
    runner.sync_monitor_job(m)
    task_id = None
    if req.run_immediately:
        task_id = await runner.trigger_monitor_run(m["id"])
    return {"monitor": db.get_monitor(m["id"]), "triggered_task_id": task_id}


@app.patch("/api/monitors/{monitor_id}")
async def api_patch_monitor(monitor_id: int, req: MonitorPatchReq):
    updates = {k: v for k, v in req.dict().items() if v is not None}
    m = db.update_monitor(monitor_id, updates)
    if not m:
        raise HTTPException(404, "监控计划不存在")
    runner.sync_monitor_job(m)
    return db.get_monitor(monitor_id)


@app.delete("/api/monitors/{monitor_id}")
async def api_delete_monitor(monitor_id: int):
    runner.remove_monitor_job(monitor_id)
    ok = db.delete_monitor(monitor_id)
    if not ok:
        raise HTTPException(404, "监控计划不存在")
    return {"ok": True}


@app.post("/api/monitors/{monitor_id}/run-now")
async def api_run_monitor_now(monitor_id: int):
    if not db.get_monitor(monitor_id):
        raise HTTPException(404, "监控计划不存在")
    task_id = await runner.trigger_monitor_run(monitor_id)
    return {"ok": True, "task_id": task_id}


# --- Site-wide SEO Keyword Inventory & Category Management ---
@app.get("/api/site-scans")
async def api_list_site_scans(limit: int = Query(default=20, ge=1, le=100)):
    return {"items": db.list_site_scans(limit=limit)}


@app.post("/api/site-scans")
async def api_create_site_scan(req: SiteScanCreateReq):
    norm_url = site_scanner.normalize_site_url(req.site_url)
    domain = urllib.parse.urlparse(norm_url).netloc
    scan_id = db.create_site_scan(site_url=norm_url, domain=domain)
    runner.schedule_site_scan_background(scan_id, max_pages=req.max_pages)
    return db.get_site_scan(scan_id)


@app.get("/api/site-scans/{scan_id}")
async def api_get_site_scan(scan_id: int):
    s = db.get_site_scan(scan_id)
    if not s:
        raise HTTPException(404, "全站扫描记录不存在")
    return s


@app.delete("/api/site-scans/{scan_id}")
async def api_delete_site_scan(scan_id: int):
    ok = db.delete_site_scan(scan_id)
    if not ok:
        raise HTTPException(404, "全站扫描记录不存在")
    return {"ok": True}


@app.get("/api/site-scans/{scan_id}/stream")
async def api_stream_site_scan(scan_id: int):
    s = db.get_site_scan(scan_id)
    if not s:
        raise HTTPException(404, "全站扫描记录不存在")

    async def event_gen():
        init_payload = {
            "scan_id": scan_id,
            "status": s["status"],
            "progress": s["progress"],
            "message": s["progress_msg"],
        }
        yield f"data: {json.dumps(init_payload, ensure_ascii=False)}\n\n"
        if s["status"] in ("completed", "failed"):
            return

        q = runner.subscribe_site_scan(scan_id)
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
                    if msg.get("status") in ("completed", "failed"):
                        break
                except asyncio.TimeoutError:
                    cur = db.get_site_scan(scan_id)
                    if not cur:
                        break
                    hb = {
                        "scan_id": scan_id,
                        "status": cur["status"],
                        "progress": cur["progress"],
                        "message": cur["progress_msg"],
                    }
                    yield f"data: {json.dumps(hb, ensure_ascii=False)}\n\n"
                    if cur["status"] in ("completed", "failed"):
                        break
        finally:
            runner.unsubscribe_site_scan(scan_id, q)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.get("/api/site-scans/{scan_id}/keywords")
async def api_site_scan_keywords(
    scan_id: int,
    category: str = "all",
    source: str = "all",
    priority: str = "all",
    status: str = "all",
    search: str = "",
    sort_by: str = "default",
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    return db.get_site_keywords(
        scan_id=scan_id,
        category=category,
        source=source,
        priority=priority,
        status=status,
        search=search,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )


@app.post("/api/site-scans/{scan_id}/keywords")
async def api_add_site_keyword(scan_id: int, req: SiteKeywordCreateReq):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    item = db.add_manual_site_keyword(
        scan_id=scan_id,
        keyword=req.keyword,
        category=req.category,
        sub_category=req.sub_category,
        priority=req.priority,
        status=req.status,
        notes=req.notes,
        target_url=req.target_url,
    )
    return {"item": item, "scan": db.get_site_scan(scan_id)}


@app.patch("/api/site-keywords/{kw_id}")
async def api_patch_site_keyword(kw_id: int, req: SiteKeywordPatchReq):
    updates = {k: v for k, v in req.dict().items() if v is not None}
    item = db.update_site_keyword(kw_id, updates)
    if not item:
        raise HTTPException(404, "关键词记录不存在")
    return {"item": item, "scan": db.get_site_scan(item["scan_id"])}


@app.post("/api/site-keywords/batch")
async def api_batch_site_keywords(req: SiteKeywordBatchReq):
    res = db.batch_update_site_keywords(
        ids=req.ids,
        action=req.action,
        category=req.category,
        sub_category=req.sub_category,
        priority=req.priority,
        status=req.status,
    )
    if not res.get("ok"):
        raise HTTPException(400, "未找到可更新的关键词或未指定修改项")
    scan = db.get_site_scan(res["scan_ids"][0]) if res.get("scan_ids") else None
    return {**res, "scan": scan}


@app.get("/api/site-scans/{scan_id}/pages")
async def api_site_scan_pages(
    scan_id: int,
    category: str = "all",
    issue: str = "all",
    search: str = "",
    limit: int = Query(default=150, ge=1, le=1500),
    offset: int = Query(default=0, ge=0),
):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    return db.get_site_pages(
        scan_id=scan_id,
        category=category,
        issue=issue,
        search=search,
        limit=limit,
        offset=offset,
    )


@app.get("/api/site-scans/{scan_id}/export/excel")
async def api_export_site_scan_excel(scan_id: int):
    scan = db.get_site_scan(scan_id)
    if not scan:
        raise HTTPException(404, "全站扫描记录不存在")
    if scan["status"] != "completed":
        raise HTTPException(400, "全站扫描尚未完成，暂无法导出 Excel")
    keywords = db.get_all_site_keywords(scan_id)
    pages = db.get_all_site_pages(scan_id)
    data = excel_exporter.build_site_scan_excel_bytes(scan, keywords, pages)
    fname = f"全站SEO关键词归类_{scan['domain']}_#{scan_id}.xlsx"
    encoded = urllib.parse.quote(fname)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@app.post("/api/site-scans/{scan_id}/reclassify-types")
async def api_reclassify_site_types(scan_id: int):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    scan = db.reclassify_site_scan_keyword_types(scan_id, site_scanner.classify_keyword_priority)
    return {"ok": True, "scan": scan}


@app.get("/api/site-scans/{scan_id}/optimizations")
async def api_list_site_optimizations(scan_id: int):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    return {"items": db.list_site_category_optimizations(scan_id)}


@app.get("/api/site-scans/{scan_id}/optimize")
async def api_get_site_optimization(scan_id: int, category: str = Query(..., min_length=1)):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    rec = db.get_site_category_optimization(scan_id, category)
    return {"exists": bool(rec), "item": rec}


@app.post("/api/site-scans/{scan_id}/optimize")
async def api_generate_site_optimization(scan_id: int, req: CategoryOptimizeReq):
    scan = db.get_site_scan(scan_id)
    if not scan:
        raise HTTPException(404, "全站扫描记录不存在")
    cat = req.category.strip()
    kws = db.get_site_keywords(scan_id=scan_id, category=cat, limit=5000, offset=0)["items"]
    pages = db.get_site_pages(scan_id=scan_id, category=cat, limit=2000, offset=0)["items"]
    if not kws and not pages:
        raise HTTPException(400, f"分类「{cat}」暂无关键词或页面数据")

    settings = db.get_settings()
    report = await category_optimizer.generate_category_optimization(
        scan=scan,
        category=cat,
        keywords=kws,
        pages=pages,
        settings=settings,
        fetch_market_hot=req.fetch_market_hot,
    )
    saved = db.save_site_category_optimization(scan_id, cat, report)
    return {"ok": True, "item": saved}


@app.post("/api/site-scans/{scan_id}/optimize/apply-adds")
async def api_apply_optimization_adds(scan_id: int, req: ApplyCategoryAddsReq):
    if not db.get_site_scan(scan_id):
        raise HTTPException(404, "全站扫描记录不存在")
    existing = {
        (k["keyword"] or "").strip().lower()
        for k in db.get_site_keywords(scan_id=scan_id, category=req.category, limit=5000, offset=0)["items"]
    }
    added = 0
    for it in req.items:
        kw = str(it.get("keyword") or "").strip()
        if not kw or kw.lower() in existing:
            continue
        db.add_manual_site_keyword(
            scan_id=scan_id,
            keyword=kw,
            category=req.category,
            sub_category=str(it.get("placement") or "AI建议补齐"),
            priority=str(it.get("keyword_type") or "业务功能词"),
            status="规划待上线",
            notes=str(it.get("reason") or "AI一键建议补齐")[:120],
            target_url=str(it.get("recommended_url") or ""),
        )
        existing.add(kw.lower())
        added += 1
    return {"ok": True, "added": added, "scan": db.get_site_scan(scan_id)}


@app.get("/api/site-scans/{scan_id}/optimize/export/excel")
async def api_export_category_opt_excel(scan_id: int, category: str = Query(..., min_length=1)):
    scan = db.get_site_scan(scan_id)
    if not scan:
        raise HTTPException(404, "全站扫描记录不存在")
    rec = db.get_site_category_optimization(scan_id, category)
    if not rec:
        raise HTTPException(404, f"尚未为分类「{category}」生成优化建议")
    data = excel_exporter.build_category_optimization_excel_bytes(scan, rec)
    fname = f"SEO分类优化改版单_{category}_#{scan_id}.xlsx"
    encoded = urllib.parse.quote(fname)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )
