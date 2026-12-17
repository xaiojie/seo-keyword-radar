from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any, Dict, List, Set

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from . import crawler, db, llm_advisor, serp, site_scanner

# In-memory SSE subscriber queues keyed by task_id / scan_id
_SUBSCRIBERS: Dict[int, Set[asyncio.Queue]] = {}
_SITE_SCAN_SUBSCRIBERS: Dict[int, Set[asyncio.Queue]] = {}
_SCHEDULER: AsyncIOScheduler = AsyncIOScheduler()


def subscribe(task_id: int) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _SUBSCRIBERS.setdefault(task_id, set()).add(q)
    return q


def unsubscribe(task_id: int, q: asyncio.Queue) -> None:
    subs = _SUBSCRIBERS.get(task_id)
    if subs and q in subs:
        subs.remove(q)


def _publish(task_id: int, payload: Dict[str, Any]) -> None:
    for q in list(_SUBSCRIBERS.get(task_id, set())):
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            pass


async def execute_task(task_id: int) -> None:
    task = db.get_task(task_id)
    if not task:
        return

    settings = db.get_settings()

    def progress_cb(pct: int, msg: str, status: str = "running") -> None:
        db.update_task_progress(task_id, pct, msg, status=status)
        _publish(task_id, {"task_id": task_id, "status": status, "progress": pct, "message": msg})

    try:
        progress_cb(5, "任务已启动，正在准备竞品清单与采集配置...", "running")

        competitor_items: List[Dict[str, str]] = [
            {"url": u.strip(), "name": "", "source": "manual"}
            for u in task["competitor_urls"]
            if u.strip()
        ]

        # Optional SERP auto-discovery
        serp_note = ""
        if task["auto_serp"]:
            serp_prov = settings.get("serp_provider", "none")
            progress_cb(8, f"正在通过 SERP API ({serp_prov}) 自动发现头部竞品...")
            discovered, serp_note = await serp.discover_competitors(
                provider=serp_prov,
                api_key=serp.get_provider_key(settings, serp_prov),
                core_keywords=task["core_keywords"],
                own_url=task["target_url"],
                max_competitors=int(settings.get("serp_max_competitors", "8") or 8),
                extra_keys={
                    "bocha": settings.get("serp_key_bocha", ""),
                    "serper": settings.get("serp_key_serper", ""),
                    "serpapi": settings.get("serp_key_serpapi", ""),
                    "tavily": settings.get("serp_key_tavily", ""),
                },
            )
            existing_urls = {c["url"].rstrip("/") for c in competitor_items}
            for d in discovered:
                if d["url"].rstrip("/") not in existing_urls:
                    competitor_items.append(d)
                    existing_urls.add(d["url"].rstrip("/"))
            progress_cb(11, serp_note)

        zh_engines = [e.strip() for e in settings.get("default_engines_zh", "").split(",") if e.strip()]
        en_engines = [e.strip() for e in settings.get("default_engines_en", "").split(",") if e.strip()]

        summary, keyword_rows, clean_audits = await crawler.run_full_crawl(
            target_url=task["target_url"],
            core_keywords=task["core_keywords"],
            competitor_items=competitor_items,
            lang_mode=task["lang_mode"],
            depth=task["depth"],
            zh_engines=zh_engines or None,
            en_engines=en_engines or None,
            progress_cb=lambda p, m: progress_cb(p, m),
        )
        if serp_note:
            summary["serp_note"] = serp_note

        # Generate TDK / FAQ / Content optimization advice
        own_audit = clean_audits[0] if clean_audits else {}
        llm_provider = settings.get("llm_provider", "deepseek")
        llm_ready = (
            settings.get("llm_enabled") == "true"
            and (bool(settings.get("llm_api_key", "").strip()) or llm_provider == "ollama")
        )
        if task["auto_llm"] and llm_ready:
            progress_cb(90, f"正在调用大模型 ({llm_provider} / {settings.get('llm_model')}) 生成 TDK 改写与 FAQ JSON-LD...")
            advice = await llm_advisor.generate_llm_advice(
                base_url=settings.get("llm_base_url", ""),
                api_key=settings.get("llm_api_key", ""),
                model=settings.get("llm_model", ""),
                target_url=task["target_url"],
                core_keywords=task["core_keywords"],
                own_audit=own_audit,
                keywords=keyword_rows,
                comp_audits=clean_audits[1:],
                provider=llm_provider,
            )
        else:
            progress_cb(92, "正在基于全网高热缺口词生成 TDK 改写草案与 FAQ 结构化数据...")
            advice = llm_advisor.generate_rule_based_advice(
                target_url=task["target_url"],
                core_keywords=task["core_keywords"],
                own_audit=own_audit,
                keywords=keyword_rows,
                comp_audits=clean_audits[1:],
            )

        db.complete_task(task_id, summary, advice, keyword_rows, clean_audits)

        if task.get("monitor_id"):
            m = db.get_monitor(task["monitor_id"])
            if m:
                nxt = (datetime.now() + timedelta(hours=m["interval_hours"])).strftime("%Y-%m-%d %H:%M:%S")
                db.update_monitor(m["id"], {"last_run_at": db.now_str(), "next_run_at": nxt})

        _publish(
            task_id,
            {
                "task_id": task_id,
                "status": "completed",
                "progress": 100,
                "message": "全网爬取与对比分析已完成",
            },
        )
    except Exception as e:
        err = str(e)[:300]
        db.fail_task(task_id, err)
        _publish(
            task_id,
            {
                "task_id": task_id,
                "status": "failed",
                "progress": 100,
                "message": f"执行失败：{err}",
            },
        )


def schedule_task_background(task_id: int) -> None:
    asyncio.create_task(execute_task(task_id))


def subscribe_site_scan(scan_id: int) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _SITE_SCAN_SUBSCRIBERS.setdefault(scan_id, set()).add(q)
    return q


def unsubscribe_site_scan(scan_id: int, q: asyncio.Queue) -> None:
    subs = _SITE_SCAN_SUBSCRIBERS.get(scan_id)
    if subs and q in subs:
        subs.remove(q)


def _publish_site_scan(scan_id: int, payload: Dict[str, Any]) -> None:
    for q in list(_SITE_SCAN_SUBSCRIBERS.get(scan_id, set())):
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            pass


async def execute_site_scan(scan_id: int, max_pages: int = 1200) -> None:
    scan = db.get_site_scan(scan_id)
    if not scan:
        return

    async def progress_cb(pct: int, msg: str, status: str = "running") -> None:
        db.update_site_scan_progress(scan_id, pct, msg, status=status)
        _publish_site_scan(
            scan_id,
            {"scan_id": scan_id, "status": status, "progress": pct, "message": msg},
        )

    try:
        await progress_cb(2, f"开始扫描全站：{scan['site_url']}", "running")
        result = await site_scanner.run_full_site_scan(
            site_url=scan["site_url"],
            max_pages=max_pages,
            progress_cb=lambda p, m: progress_cb(p, m),
        )
        db.complete_site_scan(
            scan_id=scan_id,
            summary=result["summary"],
            category_stats=result["category_stats"],
            pages=result["pages"],
            keywords=result["keywords"],
        )
        _publish_site_scan(
            scan_id,
            {
                "scan_id": scan_id,
                "status": "completed",
                "progress": 100,
                "message": "全站 SEO 关键词扫描与归类已完成",
            },
        )
    except Exception as e:
        err = str(e)[:300]
        db.fail_site_scan(scan_id, err)
        _publish_site_scan(
            scan_id,
            {
                "scan_id": scan_id,
                "status": "failed",
                "progress": 100,
                "message": f"扫描失败：{err}",
            },
        )


def schedule_site_scan_background(scan_id: int, max_pages: int = 1200) -> None:
    asyncio.create_task(execute_site_scan(scan_id, max_pages=max_pages))


async def trigger_monitor_run(monitor_id: int) -> int:
    m = db.get_monitor(monitor_id)
    if not m:
        raise ValueError("Monitor not found")
    task_id = db.create_task(
        name=f"[定时复测] {m['name']}",
        target_url=m["target_url"],
        core_keywords=m["core_keywords"],
        competitor_urls=m["competitor_urls"],
        lang_mode=m["lang_mode"],
        depth=m["depth"],
        auto_serp=m["auto_serp"],
        auto_llm=m["auto_llm"],
        monitor_id=m["id"],
    )
    schedule_task_background(task_id)
    return task_id


def sync_monitor_job(monitor: Dict[str, Any]) -> None:
    job_id = f"monitor_{monitor['id']}"
    if _SCHEDULER.get_job(job_id):
        _SCHEDULER.remove_job(job_id)

    if not monitor.get("enabled"):
        db.update_monitor(monitor["id"], {"next_run_at": "已暂停"})
        return

    hours = max(1, int(monitor.get("interval_hours", 168)))
    job = _SCHEDULER.add_job(
        trigger_monitor_run,
        trigger=IntervalTrigger(hours=hours),
        args=[monitor["id"]],
        id=job_id,
        replace_existing=True,
    )
    nxt = job.next_run_time.strftime("%Y-%m-%d %H:%M:%S") if job.next_run_time else ""
    db.update_monitor(monitor["id"], {"next_run_at": nxt})


def remove_monitor_job(monitor_id: int) -> None:
    job_id = f"monitor_{monitor_id}"
    if _SCHEDULER.get_job(job_id):
        _SCHEDULER.remove_job(job_id)


def start_scheduler() -> None:
    if not _SCHEDULER.running:
        _SCHEDULER.start()
    for m in db.list_monitors():
        if m.get("enabled"):
            sync_monitor_job(m)


def stop_scheduler() -> None:
    if _SCHEDULER.running:
        _SCHEDULER.shutdown(wait=False)
