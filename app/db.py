from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.environ.get("SEO_RADAR_DB", os.path.join(DATA_DIR, "seo_radar.db"))

DEFAULT_SETTINGS = {
    "serp_provider": "none",          # none | auto_dual | bocha | serper | serpapi | serpapi_baidu | tavily
    "serp_api_key": "",
    "serp_key_bocha": "",
    "serp_key_serper": "",
    "serp_key_serpapi": "",
    "serp_key_tavily": "",
    "serp_max_competitors": "8",
    "llm_enabled": "false",
    "llm_provider": "deepseek",
    "llm_base_url": "https://api.deepseek.com",
    "llm_api_key": "",
    "llm_model": "deepseek-flash",
    "default_engines_zh": "baidu,bing_cn,google_cn,so360,bilibili,youtube",
    "default_engines_en": "google_en,bing_en,youtube_en",
}


def now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS monitors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                target_url TEXT NOT NULL,
                core_keywords_json TEXT NOT NULL,
                competitor_urls_json TEXT NOT NULL DEFAULT '[]',
                lang_mode TEXT NOT NULL DEFAULT 'both',
                depth TEXT NOT NULL DEFAULT 'standard',
                auto_serp INTEGER NOT NULL DEFAULT 0,
                auto_llm INTEGER NOT NULL DEFAULT 1,
                interval_hours INTEGER NOT NULL DEFAULT 168,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_run_at TEXT DEFAULT '',
                next_run_at TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                target_url TEXT NOT NULL,
                core_keywords_json TEXT NOT NULL,
                competitor_urls_json TEXT NOT NULL DEFAULT '[]',
                lang_mode TEXT NOT NULL DEFAULT 'both',
                depth TEXT NOT NULL DEFAULT 'standard',
                auto_serp INTEGER NOT NULL DEFAULT 0,
                auto_llm INTEGER NOT NULL DEFAULT 1,
                monitor_id INTEGER DEFAULT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                progress INTEGER NOT NULL DEFAULT 0,
                progress_msg TEXT NOT NULL DEFAULT '等待调度...',
                error_msg TEXT DEFAULT '',
                summary_json TEXT DEFAULT '{}',
                advice_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                completed_at TEXT DEFAULT '',
                FOREIGN KEY (monitor_id) REFERENCES monitors(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS keywords (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                keyword TEXT NOT NULL,
                lang TEXT NOT NULL,
                heat_score REAL NOT NULL,
                engines_count INTEGER NOT NULL,
                seeds_count INTEGER NOT NULL,
                hits INTEGER NOT NULL,
                best_rank INTEGER NOT NULL,
                avg_rank REAL NOT NULL,
                engines TEXT NOT NULL,
                primary_intent TEXT NOT NULL,
                all_intents TEXT NOT NULL,
                coverage_status TEXT NOT NULL,
                comp_tdk_hits INTEGER NOT NULL DEFAULT 0,
                comp_body_hits INTEGER NOT NULL DEFAULT 0,
                priority TEXT NOT NULL,
                sample_seeds TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_kw_task_heat ON keywords(task_id, lang, heat_score DESC);
            CREATE INDEX IF NOT EXISTS idx_kw_task_cov ON keywords(task_id, coverage_status);

            CREATE TABLE IF NOT EXISTS page_audits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                is_own INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'manual',
                url TEXT NOT NULL,
                http_status TEXT NOT NULL,
                title TEXT DEFAULT '',
                title_len INTEGER DEFAULT 0,
                meta_keywords TEXT DEFAULT '',
                meta_description TEXT DEFAULT '',
                desc_len INTEGER DEFAULT 0,
                h1 TEXT DEFAULT '',
                h2_list TEXT DEFAULT '',
                canonical TEXT DEFAULT '',
                hreflang_count INTEGER DEFAULT 0,
                schemas TEXT DEFAULT '',
                body_len INTEGER DEFAULT 0,
                tech_score INTEGER DEFAULT 0,
                FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_audit_task ON page_audits(task_id, is_own DESC);
            """
        )
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v)
            )


# ---------------- Settings ----------------
def get_settings() -> Dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        data = dict(DEFAULT_SETTINGS)
        for r in rows:
            data[r["key"]] = r["value"]
        return data


def update_settings(updates: Dict[str, Any]) -> Dict[str, str]:
    with get_conn() as conn:
        for k, v in updates.items():
            if k in DEFAULT_SETTINGS:
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, str(v) if v is not None else ""),
                )
    return get_settings()


# ---------------- Tasks ----------------
def create_task(
    name: str,
    target_url: str,
    core_keywords: List[str],
    competitor_urls: List[str],
    lang_mode: str = "both",
    depth: str = "standard",
    auto_serp: bool = False,
    auto_llm: bool = True,
    monitor_id: Optional[int] = None,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO tasks (
                name, target_url, core_keywords_json, competitor_urls_json,
                lang_mode, depth, auto_serp, auto_llm, monitor_id,
                status, progress, progress_msg, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 0, '任务已创建，准备启动...', ?)
            """,
            (
                name,
                target_url.strip(),
                json.dumps(core_keywords, ensure_ascii=False),
                json.dumps(competitor_urls, ensure_ascii=False),
                lang_mode,
                depth,
                1 if auto_serp else 0,
                1 if auto_llm else 0,
                monitor_id,
                now_str(),
            ),
        )
        return int(cur.lastrowid)


def update_task_progress(
    task_id: int,
    progress: int,
    msg: str,
    status: Optional[str] = None,
) -> None:
    with get_conn() as conn:
        if status:
            conn.execute(
                "UPDATE tasks SET progress=?, progress_msg=?, status=? WHERE id=?",
                (progress, msg, status, task_id),
            )
        else:
            conn.execute(
                "UPDATE tasks SET progress=?, progress_msg=? WHERE id=?",
                (progress, msg, task_id),
            )


def fail_task(task_id: int, error_msg: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE tasks SET status='failed', error_msg=?, progress_msg=?, completed_at=? WHERE id=?",
            (error_msg, f"执行失败：{error_msg[:120]}", now_str(), task_id),
        )


def complete_task(
    task_id: int,
    summary: Dict[str, Any],
    advice: Dict[str, Any],
    keywords: List[Dict[str, Any]],
    audits: List[Dict[str, Any]],
) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM keywords WHERE task_id=?", (task_id,))
        conn.execute("DELETE FROM page_audits WHERE task_id=?", (task_id,))

        conn.executemany(
            """
            INSERT INTO keywords (
                task_id, keyword, lang, heat_score, engines_count, seeds_count,
                hits, best_rank, avg_rank, engines, primary_intent, all_intents,
                coverage_status, comp_tdk_hits, comp_body_hits, priority, sample_seeds
            ) VALUES (
                :task_id, :keyword, :lang, :heat_score, :engines_count, :seeds_count,
                :hits, :best_rank, :avg_rank, :engines, :primary_intent, :all_intents,
                :coverage_status, :comp_tdk_hits, :comp_body_hits, :priority, :sample_seeds
            )
            """,
            [{**k, "task_id": task_id} for k in keywords],
        )

        conn.executemany(
            """
            INSERT INTO page_audits (
                task_id, name, is_own, source, url, http_status,
                title, title_len, meta_keywords, meta_description, desc_len,
                h1, h2_list, canonical, hreflang_count, schemas, body_len, tech_score
            ) VALUES (
                :task_id, :name, :is_own, :source, :url, :http_status,
                :title, :title_len, :meta_keywords, :meta_description, :desc_len,
                :h1, :h2_list, :canonical, :hreflang_count, :schemas, :body_len, :tech_score
            )
            """,
            [{**a, "task_id": task_id} for a in audits],
        )

        conn.execute(
            """
            UPDATE tasks
            SET status='completed', progress=100, progress_msg='全网爬取与对比分析已完成',
                summary_json=?, advice_json=?, completed_at=?
            WHERE id=?
            """,
            (
                json.dumps(summary, ensure_ascii=False),
                json.dumps(advice, ensure_ascii=False),
                now_str(),
                task_id,
            ),
        )


def update_task_advice(task_id: int, advice: Dict[str, Any]) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE tasks SET advice_json=? WHERE id=?",
            (json.dumps(advice, ensure_ascii=False), task_id),
        )


def _row_to_task(r: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "target_url": r["target_url"],
        "core_keywords": json.loads(r["core_keywords_json"] or "[]"),
        "competitor_urls": json.loads(r["competitor_urls_json"] or "[]"),
        "lang_mode": r["lang_mode"],
        "depth": r["depth"],
        "auto_serp": bool(r["auto_serp"]),
        "auto_llm": bool(r["auto_llm"]),
        "monitor_id": r["monitor_id"],
        "status": r["status"],
        "progress": r["progress"],
        "progress_msg": r["progress_msg"],
        "error_msg": r["error_msg"],
        "summary": json.loads(r["summary_json"] or "{}"),
        "advice": json.loads(r["advice_json"] or "{}"),
        "created_at": r["created_at"],
        "completed_at": r["completed_at"],
    }


def list_tasks(limit: int = 50) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_task(r) for r in rows]


def get_task(task_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return _row_to_task(r) if r else None


def delete_task(task_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        return cur.rowcount > 0


def get_task_keywords(
    task_id: int,
    lang: Optional[str] = None,
    coverage: Optional[str] = None,
    priority: Optional[str] = None,
    intent: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 500,
    offset: int = 0,
) -> Dict[str, Any]:
    clauses = ["task_id=?"]
    params: List[Any] = [task_id]
    if lang and lang != "all":
        clauses.append("lang=?")
        params.append(lang)
    if coverage and coverage != "all":
        clauses.append("coverage_status=?")
        params.append(coverage)
    if priority and priority != "all":
        clauses.append("priority=?")
        params.append(priority)
    if intent and intent != "all":
        clauses.append("primary_intent=?")
        params.append(intent)
    if search:
        clauses.append("LOWER(keyword) LIKE ?")
        params.append(f"%{search.strip().lower()}%")

    where = " AND ".join(clauses)
    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM keywords WHERE {where}", params
        ).fetchone()["c"]
        rows = conn.execute(
            f"""
            SELECT * FROM keywords WHERE {where}
            ORDER BY CASE WHEN lang='zh' THEN 0 ELSE 1 END, heat_score DESC, engines_count DESC, best_rank ASC
            LIMIT ? OFFSET ?
            """,
            params + [limit, offset],
        ).fetchall()
        return {"total": total, "items": [dict(r) for r in rows]}


def get_all_task_keywords(task_id: int) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM keywords WHERE task_id=?
            ORDER BY CASE WHEN lang='zh' THEN 0 ELSE 1 END, heat_score DESC, engines_count DESC, best_rank ASC
            """,
            (task_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_task_audits(task_id: int) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM page_audits WHERE task_id=? ORDER BY is_own DESC, id ASC",
            (task_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# ---------------- Monitors ----------------
def _row_to_monitor(r: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "target_url": r["target_url"],
        "core_keywords": json.loads(r["core_keywords_json"] or "[]"),
        "competitor_urls": json.loads(r["competitor_urls_json"] or "[]"),
        "lang_mode": r["lang_mode"],
        "depth": r["depth"],
        "auto_serp": bool(r["auto_serp"]),
        "auto_llm": bool(r["auto_llm"]),
        "interval_hours": r["interval_hours"],
        "enabled": bool(r["enabled"]),
        "last_run_at": r["last_run_at"],
        "next_run_at": r["next_run_at"],
        "created_at": r["created_at"],
    }


def create_monitor(
    name: str,
    target_url: str,
    core_keywords: List[str],
    competitor_urls: List[str],
    lang_mode: str = "both",
    depth: str = "standard",
    auto_serp: bool = False,
    auto_llm: bool = True,
    interval_hours: int = 168,
    enabled: bool = True,
) -> Dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO monitors (
                name, target_url, core_keywords_json, competitor_urls_json,
                lang_mode, depth, auto_serp, auto_llm, interval_hours, enabled, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                target_url.strip(),
                json.dumps(core_keywords, ensure_ascii=False),
                json.dumps(competitor_urls, ensure_ascii=False),
                lang_mode,
                depth,
                1 if auto_serp else 0,
                1 if auto_llm else 0,
                max(1, int(interval_hours)),
                1 if enabled else 0,
                now_str(),
            ),
        )
        mid = int(cur.lastrowid)
        r = conn.execute("SELECT * FROM monitors WHERE id=?", (mid,)).fetchone()
        return _row_to_monitor(r)


def list_monitors() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM monitors ORDER BY id DESC").fetchall()
        monitors = [_row_to_monitor(r) for r in rows]
        for m in monitors:
            runs = conn.execute(
                """
                SELECT id, status, summary_json, created_at, completed_at
                FROM tasks WHERE monitor_id=? AND status='completed'
                ORDER BY id ASC
                """,
                (m["id"],),
            ).fetchall()
            history = []
            for rr in runs:
                s = json.loads(rr["summary_json"] or "{}")
                history.append(
                    {
                        "task_id": rr["id"],
                        "date": rr["completed_at"] or rr["created_at"],
                        "total_keywords": s.get("total_keywords", 0),
                        "top50_cov_rate": s.get("top50_cov_rate", 0),
                        "tdk_covered": s.get("tdk_covered", 0),
                        "p0_gaps": s.get("p0_gaps", 0),
                        "tech_score": s.get("own_tech_score", 0),
                    }
                )
            m["history"] = history
            m["run_count"] = len(history)
            if len(history) >= 2:
                m["delta_top50"] = round(
                    history[-1]["top50_cov_rate"] - history[-2]["top50_cov_rate"], 1
                )
                m["delta_p0"] = history[-1]["p0_gaps"] - history[-2]["p0_gaps"]
            else:
                m["delta_top50"] = None
                m["delta_p0"] = None
        return monitors


def get_monitor(monitor_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM monitors WHERE id=?", (monitor_id,)).fetchone()
        return _row_to_monitor(r) if r else None


def update_monitor(monitor_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = {
        "name", "interval_hours", "enabled", "last_run_at", "next_run_at",
        "depth", "auto_serp", "auto_llm", "lang_mode",
    }
    sets = []
    params = []
    for k, v in fields.items():
        if k in allowed:
            if k in ("enabled", "auto_serp", "auto_llm"):
                v = 1 if v else 0
            sets.append(f"{k}=?")
            params.append(v)
    if not sets:
        return get_monitor(monitor_id)
    params.append(monitor_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE monitors SET {', '.join(sets)} WHERE id=?", params)
    return get_monitor(monitor_id)


def delete_monitor(monitor_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM monitors WHERE id=?", (monitor_id,))
        return cur.rowcount > 0


def compare_two_tasks(old_task_id: int, new_task_id: int) -> Dict[str, Any]:
    old_kws = {k["keyword"].lower(): k for k in get_all_task_keywords(old_task_id)}
    new_kws = {k["keyword"].lower(): k for k in get_all_task_keywords(new_task_id)}

    newly_covered = []
    regressed = []
    new_p0_gaps = []

    for norm, nk in new_kws.items():
        ok = old_kws.get(norm)
        new_is_cov = "覆盖" in nk["coverage_status"]
        old_is_cov = ("覆盖" in ok["coverage_status"]) if ok else False
        if new_is_cov and not old_is_cov:
            newly_covered.append({"keyword": nk["keyword"], "heat_score": nk["heat_score"], "status": nk["coverage_status"]})
        elif old_is_cov and not new_is_cov:
            regressed.append({"keyword": nk["keyword"], "heat_score": nk["heat_score"], "old_status": ok["coverage_status"]})
        elif not ok and nk["priority"].startswith("P0"):
            new_p0_gaps.append({"keyword": nk["keyword"], "heat_score": nk["heat_score"], "intent": nk["primary_intent"]})

    old_t = get_task(old_task_id) or {}
    new_t = get_task(new_task_id) or {}
    return {
        "old_task": {"id": old_task_id, "date": old_t.get("completed_at"), "summary": old_t.get("summary", {})},
        "new_task": {"id": new_task_id, "date": new_t.get("completed_at"), "summary": new_t.get("summary", {})},
        "newly_covered": sorted(newly_covered, key=lambda x: -x["heat_score"])[:50],
        "regressed": sorted(regressed, key=lambda x: -x["heat_score"])[:50],
        "new_p0_gaps": sorted(new_p0_gaps, key=lambda x: -x["heat_score"])[:50],
    }
