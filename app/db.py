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

            CREATE TABLE IF NOT EXISTS site_scans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                site_url TEXT NOT NULL,
                domain TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                progress INTEGER NOT NULL DEFAULT 0,
                progress_msg TEXT NOT NULL DEFAULT '等待启动全站扫描...',
                error_msg TEXT DEFAULT '',
                total_urls INTEGER NOT NULL DEFAULT 0,
                scanned_pages INTEGER NOT NULL DEFAULT 0,
                ok_pages INTEGER NOT NULL DEFAULT 0,
                total_keywords INTEGER NOT NULL DEFAULT 0,
                category_stats_json TEXT DEFAULT '[]',
                summary_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                completed_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS site_pages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                path TEXT NOT NULL,
                http_status TEXT NOT NULL,
                category TEXT NOT NULL,
                sub_category TEXT NOT NULL DEFAULT '',
                title TEXT DEFAULT '',
                meta_keywords TEXT DEFAULT '',
                meta_description TEXT DEFAULT '',
                h1 TEXT DEFAULT '',
                h2_list TEXT DEFAULT '',
                canonical TEXT DEFAULT '',
                schemas TEXT DEFAULT '',
                keywords_count INTEGER NOT NULL DEFAULT 0,
                issues_json TEXT DEFAULT '[]',
                FOREIGN KEY (scan_id) REFERENCES site_scans(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_site_pages_scan ON site_pages(scan_id, category);

            CREATE TABLE IF NOT EXISTS site_keywords (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id INTEGER NOT NULL,
                keyword TEXT NOT NULL,
                category TEXT NOT NULL,
                sub_category TEXT NOT NULL DEFAULT '',
                sources TEXT NOT NULL DEFAULT 'meta_kw',
                page_count INTEGER NOT NULL DEFAULT 1,
                sample_urls_json TEXT NOT NULL DEFAULT '[]',
                priority TEXT NOT NULL DEFAULT '长尾词',
                status TEXT NOT NULL DEFAULT '已布局',
                notes TEXT NOT NULL DEFAULT '',
                is_manual INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (scan_id) REFERENCES site_scans(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_site_kw_scan_cat ON site_keywords(scan_id, category, priority);
            CREATE INDEX IF NOT EXISTS idx_site_kw_scan_kw ON site_keywords(scan_id, keyword);

            CREATE TABLE IF NOT EXISTS site_category_optimizations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'llm',
                model TEXT NOT NULL DEFAULT '',
                health_score INTEGER NOT NULL DEFAULT 0,
                report_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(scan_id, category),
                FOREIGN KEY (scan_id) REFERENCES site_scans(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'member',
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                expires_at REAL NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (username) REFERENCES users(username) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_sessions_exp ON sessions(expires_at);
            """
        )
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v)
            )
        # Seed preset accounts (salted PBKDF2 hashes, never overwrites customized passwords)
        from . import auth
        ts = now_str()
        for uname, pw_hash in auth.PRESET_USER_HASHES.items():
            conn.execute(
                """
                INSERT OR IGNORE INTO users (username, password_hash, role, enabled, created_at, updated_at)
                VALUES (?, ?, 'admin', 1, ?, ?)
                """,
                (uname, pw_hash, ts, ts),
            )
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))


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


# ---------------- Site-wide SEO Keyword Inventory ----------------
def _row_to_site_scan(r: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": r["id"],
        "site_url": r["site_url"],
        "domain": r["domain"],
        "status": r["status"],
        "progress": r["progress"],
        "progress_msg": r["progress_msg"],
        "error_msg": r["error_msg"],
        "total_urls": r["total_urls"],
        "scanned_pages": r["scanned_pages"],
        "ok_pages": r["ok_pages"],
        "total_keywords": r["total_keywords"],
        "category_stats": json.loads(r["category_stats_json"] or "[]"),
        "summary": json.loads(r["summary_json"] or "{}"),
        "created_at": r["created_at"],
        "completed_at": r["completed_at"],
    }


def create_site_scan(site_url: str, domain: str) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO site_scans (
                site_url, domain, status, progress, progress_msg, created_at
            ) VALUES (?, ?, 'queued', 0, '全站扫描任务已创建，准备解析站点地图...', ?)
            """,
            (site_url, domain, now_str()),
        )
        return int(cur.lastrowid)


def update_site_scan_progress(
    scan_id: int,
    progress: int,
    msg: str,
    status: Optional[str] = None,
) -> None:
    with get_conn() as conn:
        if status:
            conn.execute(
                "UPDATE site_scans SET progress=?, progress_msg=?, status=? WHERE id=?",
                (progress, msg, status, scan_id),
            )
        else:
            conn.execute(
                "UPDATE site_scans SET progress=?, progress_msg=? WHERE id=?",
                (progress, msg, scan_id),
            )


def fail_site_scan(scan_id: int, error_msg: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE site_scans SET status='failed', error_msg=?, progress_msg=?, completed_at=? WHERE id=?",
            (error_msg, f"扫描失败：{error_msg[:120]}", now_str(), scan_id),
        )


def complete_site_scan(
    scan_id: int,
    summary: Dict[str, Any],
    category_stats: List[Dict[str, Any]],
    pages: List[Dict[str, Any]],
    keywords: List[Dict[str, Any]],
) -> None:
    ts = now_str()
    with get_conn() as conn:
        conn.execute("DELETE FROM site_pages WHERE scan_id=?", (scan_id,))
        conn.execute("DELETE FROM site_keywords WHERE scan_id=?", (scan_id,))

        conn.executemany(
            """
            INSERT INTO site_pages (
                scan_id, url, path, http_status, category, sub_category,
                title, meta_keywords, meta_description, h1, h2_list,
                canonical, schemas, keywords_count, issues_json
            ) VALUES (
                :scan_id, :url, :path, :http_status, :category, :sub_category,
                :title, :meta_keywords, :meta_description, :h1, :h2_list,
                :canonical, :schemas, :keywords_count, :issues_json
            )
            """,
            [{**p, "scan_id": scan_id} for p in pages],
        )

        conn.executemany(
            """
            INSERT INTO site_keywords (
                scan_id, keyword, category, sub_category, sources, page_count,
                sample_urls_json, priority, status, notes, is_manual, updated_at
            ) VALUES (
                :scan_id, :keyword, :category, :sub_category, :sources, :page_count,
                :sample_urls_json, :priority, :status, :notes, :is_manual, :updated_at
            )
            """,
            [{**k, "scan_id": scan_id, "updated_at": ts} for k in keywords],
        )

        conn.execute(
            """
            UPDATE site_scans
            SET status='completed', progress=100, progress_msg='全站 SEO 关键词扫描与归类已完成',
                total_urls=?, scanned_pages=?, ok_pages=?, total_keywords=?,
                category_stats_json=?, summary_json=?, completed_at=?
            WHERE id=?
            """,
            (
                int(summary.get("total_urls", len(pages))),
                int(summary.get("scanned_pages", len(pages))),
                int(summary.get("ok_pages", 0)),
                len(keywords),
                json.dumps(category_stats, ensure_ascii=False),
                json.dumps(summary, ensure_ascii=False),
                ts,
                scan_id,
            ),
        )


def recompute_site_scan_stats(scan_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        scan_row = conn.execute("SELECT * FROM site_scans WHERE id=?", (scan_id,)).fetchone()
        if not scan_row:
            return None
        kw_rows = conn.execute(
            "SELECT category, COUNT(*) AS c FROM site_keywords WHERE scan_id=? GROUP BY category",
            (scan_id,),
        ).fetchall()
        pg_rows = conn.execute(
            "SELECT category, COUNT(*) AS c FROM site_pages WHERE scan_id=? GROUP BY category",
            (scan_id,),
        ).fetchall()
        prio_rows = conn.execute(
            "SELECT priority, COUNT(*) AS c FROM site_keywords WHERE scan_id=? GROUP BY priority",
            (scan_id,),
        ).fetchall()
        st_rows = conn.execute(
            "SELECT status, COUNT(*) AS c FROM site_keywords WHERE scan_id=? GROUP BY status",
            (scan_id,),
        ).fetchall()

        kw_map = {r["category"]: r["c"] for r in kw_rows}
        pg_map = {r["category"]: r["c"] for r in pg_rows}
        total_kw = sum(kw_map.values())
        cats = sorted(
            set(list(kw_map.keys()) + list(pg_map.keys())),
            key=lambda c: (-kw_map.get(c, 0), -pg_map.get(c, 0)),
        )
        cat_stats = [
            {
                "category": c,
                "keyword_count": kw_map.get(c, 0),
                "page_count": pg_map.get(c, 0),
                "pct": round(kw_map.get(c, 0) / max(1, total_kw) * 100, 1),
            }
            for c in cats
        ]
        summary = json.loads(scan_row["summary_json"] or "{}")
        summary["total_keywords"] = total_kw
        summary["category_count"] = len(cats)
        summary["priority_counts"] = {r["priority"]: r["c"] for r in prio_rows}
        summary["status_counts"] = {r["status"]: r["c"] for r in st_rows}

        conn.execute(
            "UPDATE site_scans SET total_keywords=?, category_stats_json=?, summary_json=? WHERE id=?",
            (total_kw, json.dumps(cat_stats, ensure_ascii=False), json.dumps(summary, ensure_ascii=False), scan_id),
        )
    return get_site_scan(scan_id)


def list_site_scans(limit: int = 20) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM site_scans ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_site_scan(r) for r in rows]


def get_site_scan(scan_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM site_scans WHERE id=?", (scan_id,)).fetchone()
        return _row_to_site_scan(r) if r else None


def delete_site_scan(scan_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM site_scans WHERE id=?", (scan_id,))
        return cur.rowcount > 0


def get_site_keywords(
    scan_id: int,
    category: Optional[str] = None,
    source: Optional[str] = None,
    priority: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "default",
    limit: int = 300,
    offset: int = 0,
) -> Dict[str, Any]:
    clauses = ["scan_id=?"]
    params: List[Any] = [scan_id]
    if category and category != "all":
        clauses.append("category=?")
        params.append(category)
    if source and source != "all":
        clauses.append("sources LIKE ?")
        params.append(f"%{source}%")
    if priority and priority != "all":
        clauses.append("priority=?")
        params.append(priority)
    if status and status != "all":
        clauses.append("status=?")
        params.append(status)
    if search:
        s = f"%{search.strip().lower()}%"
        clauses.append("(LOWER(keyword) LIKE ? OR LOWER(sub_category) LIKE ? OR LOWER(notes) LIKE ? OR LOWER(sample_urls_json) LIKE ?)")
        params.extend([s, s, s, s])

    where = " AND ".join(clauses)
    cat_clauses = ["scan_id=?"]
    cat_params: List[Any] = [scan_id]
    if category and category != "all":
        cat_clauses.append("category=?")
        cat_params.append(category)
    cat_where = " AND ".join(cat_clauses)

    order_map = {
        "default": "CASE priority WHEN '核心大词' THEN 0 WHEN '业务功能词' THEN 1 WHEN '场景/行业词' THEN 2 WHEN '品牌词' THEN 3 WHEN '语种长尾词' THEN 4 WHEN '问答/教程词' THEN 5 WHEN '泛用/待清理词' THEN 6 ELSE 7 END, page_count DESC, LENGTH(keyword) ASC",
        "pages_desc": "page_count DESC, LENGTH(keyword) ASC",
        "keyword_asc": "keyword ASC",
        "updated_desc": "is_manual DESC, updated_at DESC, id DESC",
    }
    order_sql = order_map.get(sort_by, order_map["default"])

    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM site_keywords WHERE {where}", params
        ).fetchone()["c"]
        type_rows = conn.execute(
            f"SELECT priority, COUNT(*) AS c FROM site_keywords WHERE {cat_where} GROUP BY priority",
            cat_params,
        ).fetchall()
        cat_total = sum(r["c"] for r in type_rows)
        type_counts = {r["priority"]: r["c"] for r in type_rows}
        rows = conn.execute(
            f"SELECT * FROM site_keywords WHERE {where} ORDER BY {order_sql} LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["sample_urls"] = json.loads(d.pop("sample_urls_json", "[]") or "[]")
            items.append(d)
        return {"total": total, "cat_total": cat_total, "type_counts": type_counts, "items": items}


def get_all_site_keywords(scan_id: int) -> List[Dict[str, Any]]:
    res = get_site_keywords(scan_id=scan_id, limit=100000, offset=0)
    return res["items"]


def add_manual_site_keyword(
    scan_id: int,
    keyword: str,
    category: str,
    sub_category: str = "手动归类",
    priority: str = "核心大词",
    status: str = "规划待上线",
    notes: str = "",
    target_url: str = "",
) -> Dict[str, Any]:
    sample_urls = []
    if target_url.strip():
        sample_urls.append({"url": target_url.strip(), "path": target_url.strip(), "title": "手动指定目标页", "category": category, "sources": ["manual"]})
    ts = now_str()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO site_keywords (
                scan_id, keyword, category, sub_category, sources, page_count,
                sample_urls_json, priority, status, notes, is_manual, updated_at
            ) VALUES (?, ?, ?, ?, 'manual', ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                scan_id,
                keyword.strip(),
                category.strip() or "未分类",
                sub_category.strip() or "手动归类",
                len(sample_urls),
                json.dumps(sample_urls, ensure_ascii=False),
                priority.strip() or "核心大词",
                status.strip() or "规划待上线",
                notes.strip(),
                ts,
            ),
        )
        kw_id = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM site_keywords WHERE id=?", (kw_id,)).fetchone()
    recompute_site_scan_stats(scan_id)
    d = dict(row)
    d["sample_urls"] = json.loads(d.pop("sample_urls_json", "[]") or "[]")
    return d


def update_site_keyword(kw_id: int, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = {"keyword", "category", "sub_category", "priority", "status", "notes"}
    sets = []
    params: List[Any] = []
    for k, v in fields.items():
        if k in allowed and v is not None:
            sets.append(f"{k}=?")
            params.append(str(v).strip())
    if not sets:
        return None
    sets.append("updated_at=?")
    params.append(now_str())
    params.append(kw_id)

    with get_conn() as conn:
        row = conn.execute("SELECT scan_id FROM site_keywords WHERE id=?", (kw_id,)).fetchone()
        if not row:
            return None
        scan_id = row["scan_id"]
        conn.execute(f"UPDATE site_keywords SET {', '.join(sets)} WHERE id=?", params)
        updated = conn.execute("SELECT * FROM site_keywords WHERE id=?", (kw_id,)).fetchone()
    recompute_site_scan_stats(scan_id)
    d = dict(updated)
    d["sample_urls"] = json.loads(d.pop("sample_urls_json", "[]") or "[]")
    return d


def batch_update_site_keywords(
    ids: List[int],
    action: str,
    category: Optional[str] = None,
    sub_category: Optional[str] = None,
    priority: Optional[str] = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    clean_ids = [int(i) for i in ids if str(i).isdigit()]
    if not clean_ids:
        return {"ok": False, "affected": 0}
    placeholders = ",".join("?" for _ in clean_ids)
    with get_conn() as conn:
        scan_rows = conn.execute(
            f"SELECT DISTINCT scan_id FROM site_keywords WHERE id IN ({placeholders})",
            clean_ids,
        ).fetchall()
        scan_ids = [r["scan_id"] for r in scan_rows]
        if not scan_ids:
            return {"ok": False, "affected": 0}

        if action == "delete":
            cur = conn.execute(
                f"DELETE FROM site_keywords WHERE id IN ({placeholders})", clean_ids
            )
            affected = cur.rowcount
        else:
            sets = ["updated_at=?"]
            params: List[Any] = [now_str()]
            if category is not None and category.strip():
                sets.append("category=?")
                params.append(category.strip())
            if sub_category is not None and sub_category.strip():
                sets.append("sub_category=?")
                params.append(sub_category.strip())
            if priority is not None and priority.strip():
                sets.append("priority=?")
                params.append(priority.strip())
            if status is not None and status.strip():
                sets.append("status=?")
                params.append(status.strip())
            if len(sets) == 1:
                return {"ok": False, "affected": 0}
            cur = conn.execute(
                f"UPDATE site_keywords SET {', '.join(sets)} WHERE id IN ({placeholders})",
                params + clean_ids,
            )
            affected = cur.rowcount

    for sid in scan_ids:
        recompute_site_scan_stats(sid)
    return {"ok": True, "affected": affected, "scan_ids": scan_ids}


def get_site_pages(
    scan_id: int,
    category: Optional[str] = None,
    issue: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 200,
    offset: int = 0,
) -> Dict[str, Any]:
    clauses = ["scan_id=?"]
    params: List[Any] = [scan_id]
    if category and category != "all":
        clauses.append("category=?")
        params.append(category)
    if issue and issue != "all":
        if issue == "any_issue":
            clauses.append("issues_json != '[]'")
        elif issue == "healthy":
            clauses.append("issues_json = '[]'")
        elif issue == "非200死链":
            clauses.append("http_status != '200'")
        elif issue == "Title重复":
            clauses.append("issues_json LIKE '%Title与%'")
        else:
            clauses.append("issues_json LIKE ?")
            params.append(f"%{issue}%")
    if search:
        s = f"%{search.strip().lower()}%"
        clauses.append("(LOWER(url) LIKE ? OR LOWER(title) LIKE ? OR LOWER(meta_keywords) LIKE ? OR LOWER(h1) LIKE ?)")
        params.extend([s, s, s, s])

    where = " AND ".join(clauses)
    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS c FROM site_pages WHERE {where}", params
        ).fetchone()["c"]
        rows = conn.execute(
            f"""
            SELECT * FROM site_pages WHERE {where}
            ORDER BY CASE WHEN http_status != '200' THEN 0 ELSE 1 END, id ASC
            LIMIT ? OFFSET ?
            """,
            params + [limit, offset],
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["issues"] = json.loads(d.pop("issues_json", "[]") or "[]")
            items.append(d)
        return {"total": total, "items": items}


def get_all_site_pages(scan_id: int) -> List[Dict[str, Any]]:
    res = get_site_pages(scan_id=scan_id, limit=100000, offset=0)
    return res["items"]


# ---------------- Site Category Optimization Reports ----------------
def save_site_category_optimization(
    scan_id: int,
    category: str,
    report: Dict[str, Any],
) -> Dict[str, Any]:
    ts = now_str()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO site_category_optimizations (
                scan_id, category, mode, model, health_score, report_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(scan_id, category) DO UPDATE SET
                mode=excluded.mode,
                model=excluded.model,
                health_score=excluded.health_score,
                report_json=excluded.report_json,
                updated_at=excluded.updated_at
            """,
            (
                scan_id,
                category,
                str(report.get("mode", "rule")),
                str(report.get("model", "")),
                int(report.get("health_score", 0)),
                json.dumps(report, ensure_ascii=False),
                ts,
                ts,
            ),
        )
    return get_site_category_optimization(scan_id, category) or {}


def get_site_category_optimization(scan_id: int, category: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        r = conn.execute(
            "SELECT * FROM site_category_optimizations WHERE scan_id=? AND category=?",
            (scan_id, category),
        ).fetchone()
        if not r:
            return None
        return {
            "id": r["id"],
            "scan_id": r["scan_id"],
            "category": r["category"],
            "mode": r["mode"],
            "model": r["model"],
            "health_score": r["health_score"],
            "report": json.loads(r["report_json"] or "{}"),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }


def list_site_category_optimizations(scan_id: int) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, scan_id, category, mode, model, health_score, created_at, updated_at
            FROM site_category_optimizations WHERE scan_id=?
            ORDER BY updated_at DESC
            """,
            (scan_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def reclassify_site_scan_keyword_types(scan_id: int, classifier_fn) -> Optional[Dict[str, Any]]:
    """
    Re-evaluate SEO keyword types (6+1 taxonomy) for non-manual keywords of an existing scan.
    """
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, keyword, category, sources, sample_urls_json FROM site_keywords WHERE scan_id=? AND is_manual=0",
            (scan_id,),
        ).fetchall()
        updates = []
        for r in rows:
            sources_set = {s.strip() for s in str(r["sources"] or "").split(",") if s.strip()}
            pages = json.loads(r["sample_urls_json"] or "[]")
            new_type = classifier_fn(r["keyword"], r["category"], sources_set, pages)
            updates.append((new_type, r["id"]))
        conn.executemany("UPDATE site_keywords SET priority=? WHERE id=?", updates)
    return recompute_site_scan_stats(scan_id)


# ---------------- Users & Auth Sessions ----------------
def get_user(username: str) -> Optional[Dict[str, Any]]:
    u = (username or "").strip().lower()
    if not u:
        return None
    with get_conn() as conn:
        r = conn.execute(
            "SELECT * FROM users WHERE LOWER(username)=?", (u,)
        ).fetchone()
        return dict(r) if r else None


def update_user_password(username: str, new_password_hash: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE users SET password_hash=?, updated_at=? WHERE username=?",
            (new_password_hash, now_str(), username),
        )
        return cur.rowcount > 0


def create_session(token: str, username: str, ttl_seconds: int) -> None:
    now_ts = time.time()
    expires_at = now_ts + max(300, int(ttl_seconds))
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now_ts,))
        conn.execute(
            "INSERT INTO sessions (token, username, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (token, username, expires_at, now_str()),
        )


def get_session_user(token: str) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    now_ts = time.time()
    with get_conn() as conn:
        r = conn.execute(
            """
            SELECT s.token, s.expires_at, u.username, u.role, u.enabled
            FROM sessions s
            JOIN users u ON u.username = s.username
            WHERE s.token=?
            """,
            (token,),
        ).fetchone()
        if not r:
            return None
        if r["expires_at"] < now_ts or not r["enabled"]:
            conn.execute("DELETE FROM sessions WHERE token=?", (token,))
            return None
        return {"username": r["username"], "role": r["role"]}


def delete_session(token: str) -> None:
    if not token:
        return
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token=?", (token,))


def delete_user_sessions(username: str, keep_token: Optional[str] = None) -> None:
    with get_conn() as conn:
        if keep_token:
            conn.execute(
                "DELETE FROM sessions WHERE username=? AND token!=?",
                (username, keep_token),
            )
        else:
            conn.execute("DELETE FROM sessions WHERE username=?", (username,))
