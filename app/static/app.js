const state = {
  currentView: "new-task",
  currentTaskId: null,
  currentTask: null,
  tasksCache: [],
  eventSource: null,
  settings: {},
  providers: [],
  kwDebounce: null,
  modelFetchDebounce: null,
  returnContext: null, // { view: 'dashboard'|'new-task', taskId?: number, regenAdvice?: boolean }
  // Site-wide SEO keyword inventory state
  siteScans: [],
  currentSiteScanId: null,
  currentSiteScan: null,
  siteEventSource: null,
  siteCategory: "all",
  siteSeoType: "all",
  siteTypeCounts: {},
  siteCatTotalKws: 0,
  siteKwOffset: 0,
  siteKwTotal: 0,
  siteKwPageSize: 100,
  siteKwCache: [],
  siteSelectedIds: new Set(),
  sitePageOffset: 0,
  sitePageTotal: 0,
  sitePageSize: 80,
  siteKwDebounce: null,
  sitePageDebounce: null,
  siteOptIndex: {},       // { [category]: { health_score, updated_at, mode } }
  currentOptRecord: null, // full saved optimization record for selected category
};

const SERP_LABELS = {
  none: "未启用",
  auto_dual: "博查 + Serper 双引擎",
  serpapi: "SerpApi · Google",
  serpapi_baidu: "SerpApi · 百度",
  bocha: "博查 AI Search",
  serper: "Serper.dev",
  tavily: "Tavily",
};

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 3000);
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("请重新登录");
  }
  if (!res.ok) {
    let errText = `HTTP ${res.status}`;
    try {
      const j = await res.json();
      errText = j.detail || JSON.stringify(j);
    } catch {}
    throw new Error(errText);
  }
  return res.json();
}

// ---------------- Navigation & Global Continuity ----------------
document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});

function switchView(viewId) {
  state.currentView = viewId;
  document.querySelectorAll(".nav-item").forEach((b) =>
    b.classList.toggle("active", b.dataset.view === viewId)
  );
  document.querySelectorAll(".view").forEach((v) =>
    v.classList.toggle("active", v.id === `view-${viewId}`)
  );
  document.querySelectorAll(".wf-step").forEach((s) =>
    s.classList.toggle("active", s.dataset.wf === viewId)
  );

  if (viewId === "dashboard" && !state.currentTaskId && state.tasksCache.length > 0) {
    openTask(state.tasksCache[0].id);
  }
  if (viewId === "site-audit") loadSiteScans();
  if (viewId === "monitors") loadMonitors();
  if (viewId === "settings") loadSettings();
}

function openSettingsFromContext(focusSection, regenAdvice = false) {
  state.returnContext = {
    view: state.currentView === "settings" ? "new-task" : state.currentView,
    taskId: state.currentTaskId,
    regenAdvice,
  };
  switchView("settings");
  const bar = document.getElementById("settings-return-bar");
  const msg = document.getElementById("settings-return-msg");
  const btn = document.getElementById("btn-return-action");
  bar.style.display = "flex";
  if (state.returnContext.view === "dashboard" && state.returnContext.taskId) {
    msg.textContent = regenAdvice
      ? `配置大模型并保存后，可一键返回任务 #${state.returnContext.taskId} 并重新生成 AI 深度优化建议`
      : `配置保存后，可一键返回任务 #${state.returnContext.taskId} 看板`;
    btn.textContent = regenAdvice
      ? `← 返回任务 #${state.returnContext.taskId} 并生成 AI 建议`
      : `← 返回任务 #${state.returnContext.taskId}`;
  } else {
    msg.textContent = "配置保存后，可一键返回新建抓取任务";
    btn.textContent = "← 返回新建抓取任务";
  }

  const cardId = focusSection === "serp" ? "card-serp-settings" : "card-llm-settings";
  setTimeout(() => {
    const el = document.getElementById(cardId);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
  }, 120);
}

async function handleReturnAfterSettings() {
  const ctx = state.returnContext;
  document.getElementById("settings-return-bar").style.display = "none";
  if (ctx && ctx.view === "dashboard" && ctx.taskId) {
    await openTask(ctx.taskId);
    if (ctx.regenAdvice) {
      // Switch to advice tab and regenerate
      document.querySelector('[data-tab="tab-advice"]').click();
      await regenCurrentAdvice();
    }
  } else {
    switchView("new-task");
  }
  state.returnContext = null;
}

// Tabs scoped to nearest .card so dashboard & site-audit tabs stay independent
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const scope = btn.closest(".card") || document;
    scope.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    scope.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    const panel = document.getElementById(btn.dataset.tab);
    if (panel) panel.classList.add("active");
    if (btn.dataset.tab === "tab-site-pages" && state.currentSiteScanId) {
      loadSitePages(0);
    }
    if (btn.dataset.tab === "tab-site-optimize" && state.currentSiteScanId) {
      loadCategoryOptimizationView();
    }
  });
});

// ---------------- Global Status Pills ----------------
function isSerpReady(s) {
  const p = s.serp_provider || "none";
  if (p === "none") return false;
  if (p === "auto_dual") return Boolean((s.serp_key_bocha || "").trim() || (s.serp_key_serper || "").trim());
  if (p === "bocha") return Boolean((s.serp_key_bocha || s.serp_api_key || "").trim());
  if (p === "serper") return Boolean((s.serp_key_serper || s.serp_api_key || "").trim());
  if (p === "serpapi" || p === "serpapi_baidu") return Boolean((s.serp_key_serpapi || s.serp_api_key || "").trim());
  if (p === "tavily") return Boolean((s.serp_key_tavily || s.serp_api_key || "").trim());
  return Boolean((s.serp_api_key || "").trim());
}

function refreshGlobalStatusPills() {
  const s = state.settings;
  const serpReady = isSerpReady(s);
  const serpPill = document.getElementById("pill-serp");
  const serpText = document.getElementById("pill-serp-text");
  serpPill.className = "status-pill " + (serpReady ? "ready" : "warn");
  serpText.textContent = serpReady
    ? `SERP: ${SERP_LABELS[s.serp_provider] || s.serp_provider}`
    : "SERP: 未配置 · 去设置";

  const provObj = state.providers.find((p) => p.id === s.llm_provider);
  const provName = provObj ? provObj.name.split("（")[0] : (s.llm_provider || "自定义");
  const llmReady =
    s.llm_enabled === "true" &&
    ((s.llm_api_key || "").trim() || s.llm_provider === "ollama") &&
    (s.llm_model || "").trim();
  const llmPill = document.getElementById("pill-llm");
  const llmText = document.getElementById("pill-llm-text");
  llmPill.className = "status-pill " + (llmReady ? "ready" : "");
  llmText.textContent = llmReady
    ? `大模型: ${provName} / ${s.llm_model}`
    : "大模型: 规则引擎 · 去接入";

  // Sync New Task form smart defaults & hints
  const serpChk = document.getElementById("f-auto-serp");
  if (serpReady && !serpChk.dataset.userTouched) {
    serpChk.checked = true;
  }
  document.getElementById("serp-status-hint").textContent = serpReady
    ? `（已就绪：${SERP_LABELS[s.serp_provider] || s.serp_provider}）`
    : "（未配置密钥）";
  document.getElementById("llm-status-hint").textContent = llmReady
    ? `（已就绪：${provName} · ${s.llm_model}）`
    : "（当前使用内置规则引擎）";
}

document.getElementById("f-auto-serp").addEventListener("change", (e) => {
  e.target.dataset.userTouched = "1";
});

// ---------------- Presets & New Task ----------------
function fillPreset(kind) {
  if (kind === "video") {
    document.getElementById("f-name").value = "翻译云-视频翻译页 SEO 对比";
    document.getElementById("f-url").value = "https://www.fanyiyun.com/home/video/";
    document.getElementById("f-keywords").value =
      "视频翻译, AI视频翻译, 在线视频翻译, 视频字幕翻译, 短剧翻译, video translator, ai video translator";
    document.getElementById("f-competitors").value = [
      "https://cn.jollytoday.com/",
      "https://www.huiyingzimu.com/",
      "https://immersivetranslate.com/zh-Hans/",
      "https://www.heygen.com/translate",
      "https://www.veed.io/tools/video-translator",
    ].join("\n");
    toast("已填入「视频翻译页」模板，点击开始即可运行");
  } else if (kind === "short_drama") {
    document.getElementById("f-name").value = "短剧出海与AI视频配音（新页规划）";
    document.getElementById("f-url").value = "";
    document.getElementById("f-keywords").value =
      "短剧翻译, 短剧出海翻译, 视频AI配音, 视频口型翻译, ai video dubbing, short drama translation";
    document.getElementById("f-competitors").value = "";
    document.getElementById("f-lang").value = "both";
    document.getElementById("f-depth").value = "standard";
    if (isSerpReady(state.settings)) {
      document.getElementById("f-auto-serp").checked = true;
    }
    toast("已填入「短剧出海 · AI视频配音（新页规划）」模板，目标 URL 已留空，将自动全网找竞品并生成建页 TDK 方案");
  } else {
    document.getElementById("f-name").value = "翻译云-移除字幕页 SEO 对比";
    document.getElementById("f-url").value = "https://www.fanyiyun.com/home/video/remove-subtitle/";
    document.getElementById("f-keywords").value =
      "视频去字幕, 去除视频字幕, AI去字幕, 硬字幕去除, remove subtitles from video, video subtitle remover";
    document.getElementById("f-competitors").value = [
      "https://www.550wai.cn/",
      "https://cn.jollytoday.com/",
      "https://vmake.ai/video-watermark-remover",
      "https://removefrom.video/",
    ].join("\n");
    toast("已填入「移除字幕页」模板，点击开始即可运行");
  }
}

function parseList(raw) {
  return raw
    .split(/[\n,，]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

// Sidebar Task List
async function loadTaskList() {
  const data = await api("/api/tasks?limit=30");
  state.tasksCache = data.items || [];
  const list = document.getElementById("sidebar-task-list");
  if (!state.tasksCache.length) {
    list.innerHTML = `<div style="padding:10px;font-size:12px;color:#64748b;">暂无历史任务</div>`;
    return;
  }
  list.innerHTML = state.tasksCache
    .map(
      (t) => `
    <div class="history-item ${t.id === state.currentTaskId ? "active" : ""}" onclick="openTask(${t.id})">
      <div class="history-name" title="${esc(t.name)}">${esc(t.name)}</div>
      <div class="history-meta">
        <span><i class="dot ${esc(t.status)}"></i>${
          t.status === "completed"
            ? `${t.summary?.total_keywords || 0}词 · 覆盖${t.summary?.top50_cov_rate ?? 0}%`
            : t.status === "failed"
            ? "失败"
            : `${t.progress}%`
        }</span>
        <span>#${t.id}</span>
      </div>
    </div>`
    )
    .join("");
}

// Submit New Task
document.getElementById("new-task-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = document.getElementById("btn-start-crawl");
  btn.disabled = true;
  try {
    const payload = {
      name: document.getElementById("f-name").value.trim(),
      target_url: document.getElementById("f-url").value.trim(),
      core_keywords: parseList(document.getElementById("f-keywords").value),
      competitor_urls: document.getElementById("f-competitors").value
        .split("\n").map((s) => s.trim()).filter(Boolean),
      lang_mode: document.getElementById("f-lang").value,
      depth: document.getElementById("f-depth").value,
      auto_serp: document.getElementById("f-auto-serp").checked,
      auto_llm: document.getElementById("f-auto-llm").checked,
    };
    const task = await api("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
    toast(`任务 #${task.id} 已启动`);
    await loadTaskList();
    openTask(task.id);
  } catch (err) {
    toast("启动失败：" + err.message);
  } finally {
    btn.disabled = false;
  }
});

async function createMonitorFromForm() {
  const name = document.getElementById("f-name").value.trim();
  const target_url = document.getElementById("f-url").value.trim();
  const core_keywords = parseList(document.getElementById("f-keywords").value);
  if (!name || !core_keywords.length) {
    toast("请先填写任务名称和核心关键词");
    return;
  }
  try {
    const res = await api("/api/monitors", {
      method: "POST",
      body: JSON.stringify({
        name,
        target_url,
        core_keywords,
        competitor_urls: document.getElementById("f-competitors").value
          .split("\n").map((s) => s.trim()).filter(Boolean),
        lang_mode: document.getElementById("f-lang").value,
        depth: document.getElementById("f-depth").value,
        auto_serp: document.getElementById("f-auto-serp").checked,
        auto_llm: document.getElementById("f-auto-llm").checked,
        interval_hours: 168,
        enabled: true,
        run_immediately: true,
      }),
    });
    toast("已创建每周定时监控并触发首次抓取！");
    loadMonitors();
    await loadTaskList();
    if (res.triggered_task_id) openTask(res.triggered_task_id);
  } catch (err) {
    toast("创建监控失败：" + err.message);
  }
}

// ---------------- Dashboard & Task Stream ----------------
async function openTask(taskId) {
  state.currentTaskId = taskId;
  switchView("dashboard");
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  const task = await api(`/api/tasks/${taskId}`);
  state.currentTask = task;
  loadTaskList();
  renderTaskHeader(task);

  if (task.status === "queued" || task.status === "running") {
    document.getElementById("dash-empty").style.display = "none";
    document.getElementById("dash-body").style.display = "none";
    document.getElementById("dash-actions").style.display = "none";
    showProgress(task.progress, task.progress_msg);
    watchTaskStream(taskId);
  } else if (task.status === "failed") {
    document.getElementById("dash-empty").style.display = "none";
    document.getElementById("dash-body").style.display = "none";
    document.getElementById("dash-actions").style.display = "flex";
    showProgress(100, `任务失败：${task.error_msg || task.progress_msg}`);
  } else {
    document.getElementById("dash-progress").style.display = "none";
    document.getElementById("dash-empty").style.display = "none";
    document.getElementById("dash-body").style.display = "block";
    document.getElementById("dash-actions").style.display = "flex";
    renderCompletedTask(task);
  }
}

function renderTaskHeader(t) {
  document.getElementById("dash-title").textContent = `#${t.id} ${t.name}`;
  const urlLabel = t.target_url ? `目标页：${t.target_url}` : "模式：新页面规划（未上线，纯词库+竞品调研）";
  document.getElementById("dash-subtitle").textContent =
    `${urlLabel}  |  核心词：${(t.core_keywords || []).join("、")}  |  时间：${t.completed_at || t.created_at}`;
}

function showProgress(pct, msg) {
  document.getElementById("dash-progress").style.display = "block";
  document.getElementById("prog-pct").textContent = `${pct}%`;
  document.getElementById("prog-msg").textContent = msg;
  document.getElementById("prog-fill").style.width = `${pct}%`;
}

function watchTaskStream(taskId) {
  const es = new EventSource(`/api/tasks/${taskId}/stream`);
  state.eventSource = es;
  es.onmessage = async (ev) => {
    const d = JSON.parse(ev.data);
    showProgress(d.progress, d.message);
    if (d.status === "completed" || d.status === "failed") {
      es.close();
      state.eventSource = null;
      await loadTaskList();
      if (state.currentTaskId === taskId) {
        openTask(taskId);
      }
    }
  };
  es.onerror = () => {
    es.close();
  };
}

async function renderCompletedTask(task) {
  const s = task.summary || {};
  document.getElementById("kpi-total").textContent = (s.total_keywords || 0).toLocaleString();
  document.getElementById("kpi-lang-split").textContent = `中文 ${s.zh_keywords || 0} / 英文 ${s.en_keywords || 0}`;
  document.getElementById("kpi-top50").textContent = `${s.top50_cov_rate ?? 0}%`;
  document.getElementById("kpi-top50-sub").textContent = `覆盖 ${s.top50_cov_count || 0} / ${s.top50_base || 50}（TDK精确 ${s.tdk_covered || 0} 词）`;
  document.getElementById("kpi-p0").textContent = s.p0_gaps || 0;
  document.getElementById("kpi-p1").textContent = `P1 重点优化 ${s.p1_gaps || 0} 词`;
  document.getElementById("kpi-tech").textContent = s.is_planning_mode
    ? "待建新页"
    : `${s.own_tech_score ?? 0} / 100`;
  document.getElementById("kpi-bodylen").textContent = s.is_planning_mode
    ? "请参考「TDK/FAQ 改写」直接建页"
    : `正文 ${(s.own_body_len || 0).toLocaleString()} 字 | ${s.own_schemas ? "有Schema" : "无Schema"}`;
  document.getElementById("kpi-pages").textContent = `${s.pages_ok || 0} / ${s.pages_audited || 0}`;
  document.getElementById("kpi-serp-note").textContent = s.serp_note || "HTTP 200 有效落地页";

  const dist = s.intent_dist || {};
  const entries = Object.entries(dist).sort((a, b) => b[1] - a[1]);
  const totalIntent = entries.reduce((acc, [, v]) => acc + v, 0) || 1;
  document.getElementById("intent-bars").innerHTML = entries
    .map(([k, v]) => {
      const pct = ((v * 100) / totalIntent).toFixed(1);
      return `<div class="intent-row">
        <span class="intent-label">${esc(k)}</span>
        <div class="intent-bar-bg"><div class="intent-bar-fill" style="width:${pct}%"></div></div>
        <span class="intent-num">${v} (${pct}%)</span>
      </div>`;
    })
    .join("");

  await Promise.all([loadKeywords(), loadAudits()]);
  renderAdvice(task.advice || {});
}

function debouncedLoadKeywords() {
  clearTimeout(state.kwDebounce);
  state.kwDebounce = setTimeout(loadKeywords, 220);
}

async function loadKeywords() {
  if (!state.currentTaskId) return;
  const qs = new URLSearchParams({
    lang: document.getElementById("kw-lang").value,
    priority: document.getElementById("kw-priority").value,
    coverage: document.getElementById("kw-cov").value,
    intent: document.getElementById("kw-intent").value,
    search: document.getElementById("kw-search").value,
    limit: "300",
  });
  const data = await api(`/api/tasks/${state.currentTaskId}/keywords?${qs}`);
  document.getElementById("kw-total-label").textContent = `匹配 ${data.total} 条（当前展示前 ${data.items.length} 条）`;
  const tbody = document.getElementById("kw-tbody");
  if (!data.items.length) {
    tbody.innerHTML = `<tr><td colspan="11" style="text-align:center;color:#64748b;padding:24px;">无匹配关键词</td></tr>`;
    return;
  }
  tbody.innerHTML = data.items
    .map((r, i) => {
      const covCls = r.coverage_status.includes("缺失")
        ? "badge-red"
        : r.coverage_status.includes("正文")
        ? "badge-amber"
        : "badge-green";
      const priCls = r.priority.startsWith("P0")
        ? "badge-red"
        : r.priority.startsWith("P1")
        ? "badge-amber"
        : r.priority.startsWith("已覆盖")
        ? "badge-green"
        : "badge-gray";
      return `<tr>
        <td>${i + 1}</td>
        <td style="font-weight:600;">${esc(r.keyword)}</td>
        <td><span class="badge badge-gray">${esc(r.lang)}</span></td>
        <td style="font-weight:700;">${Number(r.heat_score).toFixed(1)}</td>
        <td>${r.engines_count}</td>
        <td>#${r.best_rank}</td>
        <td><span class="badge badge-blue">${esc(r.primary_intent)}</span></td>
        <td><span class="badge ${covCls}">${esc(r.coverage_status)}</span></td>
        <td>${r.comp_tdk_hits} / ${r.comp_body_hits}</td>
        <td><span class="badge ${priCls}">${esc(r.priority)}</span></td>
        <td style="font-size:11.5px;color:#64748b;">${esc(r.engines)}</td>
      </tr>`;
    })
    .join("");
}

async function copyTopP0Keywords() {
  if (!state.currentTaskId) return;
  const data = await api(`/api/tasks/${state.currentTaskId}/keywords?priority=P0-高优补齐&limit=20`);
  if (!data.items.length) {
    toast("当前任务没有 P0 缺口词");
    return;
  }
  const text = data.items.map((x) => x.keyword).join(", ");
  copyText(text, `前 ${data.items.length} 个 P0 缺口词`);
}

async function loadAudits() {
  if (!state.currentTaskId) return;
  const data = await api(`/api/tasks/${state.currentTaskId}/audits`);
  const tbody = document.getElementById("audit-tbody");
  tbody.innerHTML = data.items
    .map((a) => {
      const stBadge = a.http_status === "200" ? "badge-green" : a.http_status === "PLANNING" ? "badge-blue" : "badge-red";
      const stText = a.http_status === "PLANNING" ? "待建新页" : a.http_status;
      return `<tr class="${a.is_own ? "own-row" : ""}">
        <td>
          <div>${esc(a.name)}</div>
          ${a.url ? `<a href="${esc(a.url)}" target="_blank" style="font-size:11.5px;color:#2563eb;word-break:break-all;">${esc(a.url)}</a>` : `<span style="font-size:11.5px;color:#64748b;">尚未上线（新页规划）</span>`}
        </td>
        <td><span class="badge ${a.is_own ? "badge-blue" : "badge-gray"}">${a.is_own ? (a.http_status === "PLANNING" ? "规划页" : "自有站") : esc(a.source)}</span></td>
        <td><span class="badge ${stBadge}">${esc(stText)}</span></td>
        <td style="font-weight:700;">${a.tech_score}</td>
        <td style="max-width:240px;">${esc(a.title)} <span style="color:#64748b;font-size:11px;">(${a.title_len})</span></td>
        <td style="max-width:220px;font-size:12px;">${esc((a.meta_keywords || "").slice(0, 120))}</td>
        <td style="max-width:180px;">${esc(a.h1)}</td>
        <td style="max-width:180px;font-size:12px;">${esc(a.schemas || "无")}</td>
        <td>${a.hreflang_count}</td>
        <td>${(a.body_len || 0).toLocaleString()}</td>
      </tr>`;
    })
    .join("");
}

function copyText(text, label = "内容") {
  navigator.clipboard.writeText(text).then(() => toast(`已复制${label}到剪贴板`));
}

function renderAdvice(advice) {
  const box = document.getElementById("advice-container");
  const tdk = advice.tdk_rewrite || {};
  const faqs = advice.faq_items || [];
  const plan = advice.content_plan || [];
  const wins = advice.quick_wins || [];

  const upgradeBanner =
    advice.mode !== "llm"
      ? `<div class="upgrade-banner">
          <div>
            <strong>当前为内置规则引擎草案</strong>：接入 DeepSeek / OpenAI / Gemini / 通义千问等任意模型后，可结合竞品 TDK 与全部 P0 缺口生成更自然的深度改写方案。
          </div>
          <button type="button" class="btn btn-primary btn-sm" onclick="openSettingsFromContext('llm', true)">去接入大模型（自动拉取模型）→</button>
        </div>`
      : "";

  box.innerHTML = `
    ${upgradeBanner}
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;flex-wrap:wrap;gap:8px;">
      <div>
        <span class="badge ${advice.mode === "llm" ? "badge-green" : "badge-blue"}">
          ${advice.mode === "llm" ? "大模型深度生成" : "内置规则引擎草案"}
        </span>
        <span style="font-size:12.5px;color:#64748b;margin-left:8px;">引擎：${esc(advice.model || "")}</span>
        ${advice.llm_error ? `<span class="badge badge-red" style="margin-left:8px;">LLM回退原因: ${esc(advice.llm_error)}</span>` : ""}
      </div>
    </div>

    <div class="card" style="box-shadow:none;background:#f8fafc;">
      <div class="card-title">1. TDK & H1 改写前后对照</div>
      <div class="diff-box">
        <div class="diff-old">
          <div class="diff-tag"><span>当前线上 Title</span></div>
          <div>${esc(tdk.current_title || "（空）")}</div>
        </div>
        <div class="diff-new">
          <div class="diff-tag">
            <span>建议修改后 Title</span>
            <button class="btn btn-secondary btn-sm" onclick='copyText(${JSON.stringify(tdk.suggested_title || "")}, "Title")'>复制</button>
          </div>
          <div style="font-weight:700;">${esc(tdk.suggested_title || "")}</div>
        </div>
      </div>

      <div class="diff-box">
        <div class="diff-old">
          <div class="diff-tag"><span>当前 Meta Keywords</span></div>
          <div>${esc(tdk.current_keywords || "（空）")}</div>
        </div>
        <div class="diff-new">
          <div class="diff-tag">
            <span>建议 Meta Keywords</span>
            <button class="btn btn-secondary btn-sm" onclick='copyText(${JSON.stringify(tdk.suggested_keywords || "")}, "Keywords")'>复制</button>
          </div>
          <div>${esc(tdk.suggested_keywords || "")}</div>
        </div>
      </div>

      <div class="diff-box">
        <div class="diff-old">
          <div class="diff-tag"><span>当前 Meta Description</span></div>
          <div>${esc(tdk.current_description || "（空）")}</div>
        </div>
        <div class="diff-new">
          <div class="diff-tag">
            <span>建议 Meta Description</span>
            <button class="btn btn-secondary btn-sm" onclick='copyText(${JSON.stringify(tdk.suggested_description || "")}, "Description")'>复制</button>
          </div>
          <div>${esc(tdk.suggested_description || "")}</div>
        </div>
      </div>

      <div class="diff-box">
        <div class="diff-old">
          <div class="diff-tag"><span>当前 H1</span></div>
          <div>${esc(tdk.current_h1 || "（空）")}</div>
        </div>
        <div class="diff-new">
          <div class="diff-tag">
            <span>建议 H1</span>
            <button class="btn btn-secondary btn-sm" onclick='copyText(${JSON.stringify(tdk.suggested_h1 || "")}, "H1")'>复制</button>
          </div>
          <div style="font-weight:700;">${esc(tdk.suggested_h1 || "")}</div>
        </div>
      </div>
      <div style="font-size:13px;color:#334155;"><strong>改写理由：</strong>${esc(tdk.reasons || "")}</div>
    </div>

    <div class="card" style="box-shadow:none;background:#f8fafc;">
      <div class="card-title">2. 优先落地整改清单（Quick Wins）</div>
      <ul style="padding-left:20px;font-size:13.5px;display:flex;flex-direction:column;gap:6px;">
        ${wins.map((w) => `<li>${esc(w)}</li>`).join("")}
      </ul>
    </div>

    <div class="card" style="box-shadow:none;background:#f8fafc;">
      <div class="card-title">
        <span>3. 可直接植入页面的 FAQPage JSON-LD 结构化代码</span>
        <button class="btn btn-primary btn-sm" onclick='copyText(${JSON.stringify(advice.faq_jsonld || "")}, "FAQ JSON-LD")'>复制完整 Script 代码</button>
      </div>
      <div style="margin-bottom:12px;">
        ${faqs.map((f, i) => `<div style="margin-bottom:8px;font-size:13px;"><strong>Q${i + 1}: ${esc(f.question)}</strong><div style="color:#475569;">${esc(f.answer)}</div></div>`).join("")}
      </div>
      <pre class="code-block">${esc(advice.faq_jsonld || "")}</pre>
    </div>

    <div class="card" style="box-shadow:none;background:#f8fafc;">
      <div class="card-title">4. 专题页 / 博客截流内容排期</div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>建议标题</th><th>目标截流词</th><th>页面类型</th><th>流量机会说明</th></tr></thead>
          <tbody>
            ${plan.map((p) => `<tr>
              <td style="font-weight:600;">${esc(p.title)}</td>
              <td><span class="badge badge-blue">${esc(p.target_keyword)}</span></td>
              <td><span class="badge badge-gray">${esc(p.page_type)}</span></td>
              <td>${esc(p.reason)}</td>
            </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function exportCurrentExcel() {
  if (!state.currentTaskId) return;
  window.location.href = `/api/tasks/${state.currentTaskId}/export/excel`;
}

async function rerunCurrentTask() {
  if (!state.currentTaskId) return;
  try {
    const newTask = await api(`/api/tasks/${state.currentTaskId}/rerun`, { method: "POST" });
    toast(`已启动复测任务 #${newTask.id}`);
    await loadTaskList();
    openTask(newTask.id);
  } catch (err) {
    toast("复测启动失败：" + err.message);
  }
}

async function convertCurrentToMonitor() {
  if (!state.currentTaskId) return;
  try {
    await api(`/api/tasks/${state.currentTaskId}/to-monitor`, {
      method: "POST",
      body: JSON.stringify({ interval_hours: 168 }),
    });
    toast("已转为每周定时监控，并将当前任务关联为首期基线！");
    await loadMonitors();
    switchView("monitors");
  } catch (err) {
    toast("转换失败：" + err.message);
  }
}

async function regenCurrentAdvice() {
  if (!state.currentTaskId) return;
  toast("正在重新生成优化建议，请稍候...");
  try {
    const advice = await api(`/api/tasks/${state.currentTaskId}/regenerate-advice`, { method: "POST" });
    renderAdvice(advice);
    toast(advice.mode === "llm" ? "大模型深度优化建议已更新！" : "已按规则引擎更新草案");
  } catch (err) {
    toast("生成失败：" + err.message);
  }
}

async function deleteCurrentTask() {
  if (!state.currentTaskId) return;
  if (!confirm(`确定删除任务 #${state.currentTaskId} 及其全部词库数据吗？`)) return;
  await api(`/api/tasks/${state.currentTaskId}`, { method: "DELETE" });
  state.currentTaskId = null;
  document.getElementById("dash-body").style.display = "none";
  document.getElementById("dash-actions").style.display = "none";
  document.getElementById("dash-empty").style.display = "block";
  toast("任务已删除");
  loadTaskList();
}

// ---------------- MONITORS ----------------
function renderSparklineSVG(history) {
  if (!history || history.length === 0) {
    return `<div style="font-size:12.5px;color:#64748b;">暂无历史采样记录，点击「立即复测」生成首次基线。</div>`;
  }
  const w = 500, h = 95, padX = 36, padY = 18;
  const maxVal = Math.max(50, ...history.map((x) => x.top50_cov_rate || 0));
  const stepX = history.length > 1 ? (w - padX * 2) / (history.length - 1) : 0;
  const pts = history.map((item, idx) => {
    const x = history.length > 1 ? padX + idx * stepX : w / 2;
    const y = h - padY - ((item.top50_cov_rate || 0) / maxVal) * (h - padY * 2);
    return { x, y, ...item };
  });
  const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
  return `
    <div style="display:flex;align-items:center;gap:18px;flex-wrap:wrap;">
      <svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="max-width:100%;background:#fff;border-radius:8px;border:1px solid #e2e8f0;">
        <line x1="${padX}" y1="${h - padY}" x2="${w - padX}" y2="${h - padY}" stroke="#cbd5e1" stroke-width="1"/>
        ${pts.length > 1 ? `<path d="${pathD}" fill="none" stroke="#2563eb" stroke-width="2.5"/>` : ""}
        ${pts.map((p) => `
          <circle cx="${p.x}" cy="${p.y}" r="4.5" fill="#2563eb" style="cursor:pointer" onclick="openTask(${p.task_id})"/>
          <text x="${p.x}" y="${p.y - 8}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#1e40af">${p.top50_cov_rate}%</text>
          <text x="${p.x}" y="${h - 4}" text-anchor="middle" font-size="9.5" fill="#64748b">#${p.task_id}</text>
        `).join("")}
      </svg>
      <div style="font-size:12.5px;color:#334155;">
        <div>已复测 <strong>${history.length}</strong> 次 · 最新 Top50 覆盖率 <strong>${history[history.length - 1].top50_cov_rate}%</strong> · 最新 P0 缺口 <strong>${history[history.length - 1].p0_gaps}</strong></div>
        <div style="margin-top:6px;">
          ${history.slice(-6).map((p) => `<span class="history-chip" onclick="openTask(${p.task_id})">查看 #${p.task_id} (${p.top50_cov_rate}%)</span>`).join("")}
        </div>
      </div>
    </div>`;
}

async function loadMonitors() {
  const data = await api("/api/monitors");
  document.getElementById("nav-monitor-count").textContent = data.items.length;
  const wrap = document.getElementById("monitor-list");
  if (!data.items.length) {
    wrap.innerHTML = `<div class="card empty-state"><h3>还没有定时监控计划</h3><p>可以在上方新建，或在任意已完成任务的看板顶部点击「↻ 设为定时监控」。</p></div>`;
    return;
  }
  wrap.innerHTML = data.items
    .map((m) => {
      const canDiff = m.history && m.history.length >= 2;
      const oldId = canDiff ? m.history[m.history.length - 2].task_id : null;
      const newId = canDiff ? m.history[m.history.length - 1].task_id : null;
      const deltaBadge =
        m.delta_top50 !== null
          ? `<span class="badge ${m.delta_top50 >= 0 ? "badge-green" : "badge-red"}">覆盖率变化 ${m.delta_top50 >= 0 ? "+" : ""}${m.delta_top50}%</span>`
          : "";
      return `
      <div class="monitor-card">
        <div class="monitor-top">
          <div>
            <div style="font-size:15.5px;font-weight:700;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              ${esc(m.name)}
              <span class="badge ${m.enabled ? "badge-green" : "badge-gray"}">${m.enabled ? "运行中" : "已暂停"}</span>
              <span class="badge badge-blue">每 ${m.interval_hours} 小时</span>
              ${deltaBadge}
            </div>
            <div style="font-size:12.5px;color:#64748b;margin-top:4px;">
              URL：${esc(m.target_url)} ｜ 核心词：${esc((m.core_keywords || []).join("、"))}
            </div>
            <div style="font-size:12px;color:#64748b;margin-top:2px;">
              上次执行：${esc(m.last_run_at || "尚未执行")} ｜ 下次计划：${esc(m.next_run_at || "-")}
            </div>
          </div>
          <div class="btn-group">
            <button class="btn btn-primary btn-sm" onclick="runMonitorNow(${m.id})">▶ 立即复测</button>
            ${canDiff ? `<button class="btn btn-secondary btn-sm" onclick="showDiff(${oldId}, ${newId})">对比最近两期变化</button>` : ""}
            <button class="btn btn-secondary btn-sm" onclick="toggleMonitor(${m.id}, ${!m.enabled})">${m.enabled ? "暂停" : "恢复"}</button>
            <button class="btn btn-danger btn-sm" onclick="deleteMonitor(${m.id})">删除</button>
          </div>
        </div>
        <div class="trend-wrap">${renderSparklineSVG(m.history)}</div>
      </div>`;
    })
    .join("");
}

document.getElementById("new-monitor-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await api("/api/monitors", {
      method: "POST",
      body: JSON.stringify({
        name: document.getElementById("m-name").value.trim(),
        target_url: document.getElementById("m-url").value.trim(),
        core_keywords: parseList(document.getElementById("m-keywords").value),
        competitor_urls: document.getElementById("m-competitors").value
          .split("\n").map((s) => s.trim()).filter(Boolean),
        interval_hours: parseInt(document.getElementById("m-interval").value, 10),
        auto_serp: document.getElementById("m-auto-serp").checked,
        auto_llm: document.getElementById("m-auto-llm").checked,
        run_immediately: document.getElementById("m-run-now").checked,
      }),
    });
    toast("定时监控已创建");
    e.target.reset();
    loadMonitors();
    await loadTaskList();
    if (res.triggered_task_id) openTask(res.triggered_task_id);
  } catch (err) {
    toast("创建失败：" + err.message);
  }
});

async function runMonitorNow(id) {
  const res = await api(`/api/monitors/${id}/run-now`, { method: "POST" });
  toast(`已触发复测任务 #${res.task_id}`);
  await loadTaskList();
  openTask(res.task_id);
}

async function toggleMonitor(id, enabled) {
  await api(`/api/monitors/${id}`, { method: "PATCH", body: JSON.stringify({ enabled }) });
  toast(enabled ? "监控已恢复" : "监控已暂停");
  loadMonitors();
}

async function deleteMonitor(id) {
  if (!confirm("确定删除该定时监控计划？（历史抓取任务会保留）")) return;
  await api(`/api/monitors/${id}`, { method: "DELETE" });
  toast("监控计划已删除");
  loadMonitors();
}

async function showDiff(oldId, newId) {
  const d = await api(`/api/tasks/compare?old_id=${oldId}&new_id=${newId}`);
  const box = document.getElementById("diff-modal-box");
  box.style.display = "block";
  box.innerHTML = `
    <div class="card-title">
      <span>两期复测对比：任务 #${oldId} vs 任务 #${newId}</span>
      <button class="btn btn-secondary btn-sm" onclick="document.getElementById('diff-modal-box').style.display='none'">关闭</button>
    </div>
    <div class="diff-box">
      <div class="diff-new">
        <div class="diff-tag"><span>✅ 新增覆盖词（${d.newly_covered.length}）</span></div>
        <div>${d.newly_covered.length ? d.newly_covered.slice(0, 20).map((x) => `<span class="badge badge-green" style="margin:2px;">${esc(x.keyword)} (${x.heat_score})</span>`).join("") : "本次无新增覆盖词"}</div>
      </div>
      <div class="diff-old">
        <div class="diff-tag"><span>⚠️ 覆盖退步 / 新出现 P0 缺口</span></div>
        <div>${d.regressed.length ? d.regressed.slice(0, 10).map((x) => `<span class="badge badge-red" style="margin:2px;">退步: ${esc(x.keyword)}</span>`).join("") : ""}
        ${d.new_p0_gaps.slice(0, 15).map((x) => `<span class="badge badge-amber" style="margin:2px;">新P0: ${esc(x.keyword)}</span>`).join("") || "无退步词"}</div>
      </div>
    </div>`;
  box.scrollIntoView({ behavior: "smooth" });
}

// ---------------- SETTINGS: PRESET PROVIDERS & AUTO MODEL FETCH ----------------
async function loadProviders() {
  const data = await api("/api/llm/providers");
  state.providers = data.items || [];
  const sel = document.getElementById("s-llm-provider");
  sel.innerHTML = state.providers
    .map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`)
    .join("");
}

function getSelectedProviderObj() {
  const id = document.getElementById("s-llm-provider").value;
  return state.providers.find((p) => p.id === id) || state.providers[0];
}

function populateModelSelect(models, preferredModel = "") {
  const sel = document.getElementById("s-llm-model-select");
  const customInput = document.getElementById("s-llm-model-custom");
  const unique = Array.from(new Set(models.filter(Boolean)));
  const opts = unique.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`);
  opts.push(`<option value="__custom__">✎ 手动输入自定义模型 ID...</option>`);
  sel.innerHTML = opts.join("");

  if (preferredModel && unique.includes(preferredModel)) {
    sel.value = preferredModel;
    customInput.style.display = "none";
  } else if (preferredModel) {
    // Insert saved model at top if not in fetched list
    const opt = document.createElement("option");
    opt.value = preferredModel;
    opt.textContent = `${preferredModel}（当前已保存）`;
    sel.insertBefore(opt, sel.firstChild);
    sel.value = preferredModel;
    customInput.style.display = "none";
  } else if (unique.length) {
    sel.value = unique[0];
    customInput.style.display = "none";
  } else {
    sel.value = "__custom__";
    customInput.style.display = "block";
  }
}

function getEffectiveModelName() {
  const sel = document.getElementById("s-llm-model-select").value;
  if (sel === "__custom__") {
    return document.getElementById("s-llm-model-custom").value.trim();
  }
  return sel;
}

function onModelSelectChange() {
  const sel = document.getElementById("s-llm-model-select").value;
  const customInput = document.getElementById("s-llm-model-custom");
  customInput.style.display = sel === "__custom__" ? "block" : "none";
  if (sel === "__custom__") customInput.focus();
}

function onProviderChange(skipAutoFetch = false) {
  const p = getSelectedProviderObj();
  if (!p) return;
  const isCustom = p.id === "custom";
  document.getElementById("s-llm-custom-url-wrap").style.display = isCustom ? "block" : "none";
  document.getElementById("s-llm-key").placeholder = p.key_placeholder || "sk-...";
  document.getElementById("s-llm-doc-hint").textContent = isCustom
    ? "需填写兼容 OpenAI 的接口地址"
    : `预设接口：${p.base_url}`;
  if (!isCustom) {
    document.getElementById("s-llm-url").value = p.base_url;
  }

  // Show recommended preset models immediately while live fetch runs
  const currentSaved =
    state.settings.llm_provider === p.id ? state.settings.llm_model : "";
  populateModelSelect(p.default_models || [], currentSaved);

  const key = document.getElementById("s-llm-key").value.trim();
  if (!skipAutoFetch && (key.length >= 6 || !p.requires_key)) {
    fetchModelsNow();
  } else {
    document.getElementById("s-llm-fetch-status").textContent = p.requires_key
      ? "输入密钥后自动拉取最新模型列表（当前展示推荐预设）"
      : "点击「拉取模型」自动读取本机 Ollama 已安装模型";
  }
}

function debouncedAutoFetchModels() {
  const key = document.getElementById("s-llm-key").value.trim();
  const p = getSelectedProviderObj();
  if (key.length >= 8 || (p && !p.requires_key)) {
    // Auto-enable LLM toggle so users never forget to flip it
    document.getElementById("s-llm-enabled").checked = true;
  }
  clearTimeout(state.modelFetchDebounce);
  if (key.length >= 10 || (p && !p.requires_key)) {
    state.modelFetchDebounce = setTimeout(() => fetchModelsNow(), 550);
  }
}

async function fetchModelsNow() {
  const p = getSelectedProviderObj();
  if (!p) return;
  const btn = document.getElementById("btn-fetch-models");
  const statusEl = document.getElementById("s-llm-fetch-status");
  btn.disabled = true;
  statusEl.style.color = "#2563eb";
  statusEl.textContent = `正在从 ${p.name} 拉取模型列表...`;

  try {
    const res = await api("/api/settings/fetch-models", {
      method: "POST",
      body: JSON.stringify({
        provider: p.id,
        api_key: document.getElementById("s-llm-key").value.trim(),
        base_url: document.getElementById("s-llm-url").value.trim(),
      }),
    });
    const currentModel = getEffectiveModelName();
    const fetched = res.models || p.default_models || [];
    const preferred = res.ok
      ? (fetched.includes(currentModel) ? currentModel : (fetched[0] || ""))
      : currentModel;
    populateModelSelect(fetched, preferred);
    statusEl.style.color = res.ok ? "#059669" : "#d97706";
    statusEl.textContent = res.message;
    if (res.ok) {
      document.getElementById("s-llm-enabled").checked = true;
    }
  } catch (err) {
    statusEl.style.color = "#dc2626";
    statusEl.textContent = "拉取异常：" + err.message;
  } finally {
    btn.disabled = false;
  }
}

function onSerpProviderChange() {
  const prov = document.getElementById("s-serp-provider").value;
  const otherWrap = document.getElementById("s-serp-other-wrap");
  const otherLabel = document.getElementById("s-serp-other-label");
  const otherInput = document.getElementById("s-serp-key-other");
  if (prov === "serpapi" || prov === "serpapi_baidu") {
    otherWrap.style.display = "block";
    otherLabel.textContent = "SerpApi (serpapi.com) API Key";
    otherInput.value = state.settings.serp_key_serpapi || "";
  } else if (prov === "tavily") {
    otherWrap.style.display = "block";
    otherLabel.textContent = "Tavily API Key";
    otherInput.value = state.settings.serp_key_tavily || "";
  } else {
    otherWrap.style.display = "none";
  }
}

async function loadSettings() {
  if (!state.providers.length) await loadProviders();
  const s = await api("/api/settings");
  state.settings = s;

  document.getElementById("s-serp-provider").value = s.serp_provider || "none";
  document.getElementById("s-serp-key-bocha").value = s.serp_key_bocha || "";
  document.getElementById("s-serp-key-serper").value = s.serp_key_serper || "";
  document.getElementById("s-serp-max").value = s.serp_max_competitors || "8";
  onSerpProviderChange();

  const provId = s.llm_provider || "deepseek";
  document.getElementById("s-llm-provider").value = state.providers.some((p) => p.id === provId)
    ? provId
    : "custom";
  document.getElementById("s-llm-enabled").checked = s.llm_enabled === "true";
  document.getElementById("s-llm-key").value = s.llm_api_key || "";
  document.getElementById("s-llm-url").value = s.llm_base_url || "";
  document.getElementById("s-eng-zh").value = s.default_engines_zh || "";
  document.getElementById("s-eng-en").value = s.default_engines_en || "";

  onProviderChange(true);
  // Ensure saved model is selected
  const p = getSelectedProviderObj();
  populateModelSelect(p ? p.default_models : [], s.llm_model || "");

  refreshGlobalStatusPills();
}

document.getElementById("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const p = getSelectedProviderObj();
  const key = document.getElementById("s-llm-key").value.trim();
  const enabled = document.getElementById("s-llm-enabled").checked;
  const model = getEffectiveModelName();

  const serpProv = document.getElementById("s-serp-provider").value;
  const bochaKey = document.getElementById("s-serp-key-bocha").value.trim();
  const serperKey = document.getElementById("s-serp-key-serper").value.trim();
  const otherKey = document.getElementById("s-serp-key-other").value.trim();

  const payload = {
    serp_provider: serpProv,
    serp_key_bocha: bochaKey,
    serp_key_serper: serperKey,
    serp_max_competitors: document.getElementById("s-serp-max").value,
    llm_enabled: enabled ? "true" : "false",
    llm_provider: p ? p.id : "deepseek",
    llm_base_url: document.getElementById("s-llm-url").value.trim(),
    llm_api_key: key,
    llm_model: model,
    default_engines_zh: document.getElementById("s-eng-zh").value,
    default_engines_en: document.getElementById("s-eng-en").value,
  };
  if (serpProv === "serpapi" || serpProv === "serpapi_baidu") {
    payload.serp_key_serpapi = otherKey;
    payload.serp_api_key = otherKey;
  } else if (serpProv === "tavily") {
    payload.serp_key_tavily = otherKey;
    payload.serp_api_key = otherKey;
  } else if (serpProv === "bocha") {
    payload.serp_api_key = bochaKey;
  } else if (serpProv === "serper") {
    payload.serp_api_key = serperKey;
  }

  try {
    await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    toast("全部配置已保存！");
    await loadSettings();
  } catch (err) {
    toast("保存失败：" + err.message);
  }
});

async function testSerp(overrideProvider) {
  const el = document.getElementById("serp-test-result");
  const prov = overrideProvider || document.getElementById("s-serp-provider").value;
  const bochaKey = document.getElementById("s-serp-key-bocha").value.trim();
  const serperKey = document.getElementById("s-serp-key-serper").value.trim();
  const otherKey = document.getElementById("s-serp-key-other").value.trim();
  const activeKey =
    prov === "bocha" ? bochaKey :
    prov === "serper" ? serperKey : otherKey;

  el.style.color = "#2563eb";
  el.textContent = `正在测试 ${SERP_LABELS[prov] || prov}...`;
  try {
    const res = await api("/api/settings/test-serp", {
      method: "POST",
      body: JSON.stringify({
        provider: prov,
        api_key: activeKey,
        bocha_key: bochaKey,
        serper_key: serperKey,
      }),
    });
    el.style.color = res.ok ? "#059669" : "#dc2626";
    el.textContent = res.message;
  } catch (err) {
    el.style.color = "#dc2626";
    el.textContent = err.message;
  }
}

async function testLlm() {
  const el = document.getElementById("llm-test-result");
  el.style.color = "#2563eb";
  el.textContent = "测试中...";
  try {
    const res = await api("/api/settings/test-llm", {
      method: "POST",
      body: JSON.stringify({
        provider: document.getElementById("s-llm-provider").value,
        base_url: document.getElementById("s-llm-url").value.trim(),
        api_key: document.getElementById("s-llm-key").value.trim(),
        model: getEffectiveModelName(),
      }),
    });
    el.style.color = res.ok ? "#059669" : "#dc2626";
    el.textContent = res.message;
  } catch (err) {
    el.style.color = "#dc2626";
    el.textContent = err.message;
  }
}

// ---------------- Site-wide SEO Keyword Inventory & Category Manager ----------------
const SITE_PRIORITIES = [
  "核心大词",
  "业务功能词",
  "场景/行业词",
  "品牌词",
  "语种长尾词",
  "问答/教程词",
  "泛用/待清理词",
];
const SEO_TYPE_META = {
  "核心大词": { short: "行业流量大词", tip: "搜索量最大，放首页/一级频道主入口" },
  "业务功能词": { short: "高转化工具词", tip: "用户马上要用工具，转化最值钱，必进 Title/H1" },
  "场景/行业词": { short: "B端方案词", tip: "客单高竞争小，放解决方案页" },
  "品牌词": { short: "品牌自带词", tip: "冲着品牌来的词，首页守住即可" },
  "语种长尾词": { short: "批量长尾词", tip: "多语种专页批量吃掉全站长尾流量" },
  "问答/教程词": { short: "拉新截流词", tip: "文章/FAQ拦截找方法的新用户" },
  "泛用/待清理词": { short: "建议删换", tip: "过泛或跨页堆砌的词，建议替换为精准功能词" },
};
const SITE_STATUSES = ["已布局", "需重点优化", "仅标题/H1未填Meta", "疑似重复/泛用", "规划待上线", "已忽略"];

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("show");
}

function getSiteCategoryList() {
  const cats = (state.currentSiteScan?.category_stats || []).map((c) => c.category);
  const defaults = [
    "首页与品牌总览",
    "视频翻译与AI视频",
    "文档与PDF翻译",
    "多语种/小语种互译",
    "图片与图文翻译",
    "文本与音频语音翻译",
    "格式转换工具",
    "行业解决方案",
    "API开放平台与开发者文档",
    "SEO评测与教程文章",
    "其他页面",
  ];
  return Array.from(new Set([...cats, ...defaults]));
}

function statusSelectClass(st) {
  if (st === "已布局") return "st-ok";
  if (st === "需重点优化" || st === "疑似重复/泛用") return "st-danger";
  if (st === "仅标题/H1未填Meta") return "st-warn";
  if (st === "规划待上线") return "st-info";
  return "";
}

async function loadSiteScans(autoOpenId = null) {
  try {
    const res = await api("/api/site-scans");
    state.siteScans = res.items || [];
    const latestCompleted = state.siteScans.find((s) => s.status === "completed") || state.siteScans[0];
    document.getElementById("nav-site-kw-count").textContent = latestCompleted
      ? String(latestCompleted.total_keywords || 0)
      : "0";

    const sel = document.getElementById("site-scan-select");
    if (sel) {
      sel.innerHTML = state.siteScans
        .map(
          (s) =>
            `<option value="${s.id}">#${s.id} ${esc(s.domain)} (${s.total_keywords || 0}词 · ${esc((s.completed_at || s.created_at || "").slice(5, 16))})</option>`
        )
        .join("");
    }

    if (state.siteScans.length === 0) {
      document.getElementById("site-actions").style.display = "none";
      document.getElementById("site-body").style.display = "none";
      document.getElementById("site-empty").style.display = "block";
      return;
    }

    const targetId = autoOpenId || state.currentSiteScanId || state.siteScans[0].id;
    const exists = state.siteScans.some((s) => s.id === targetId);
    await openSiteScan(exists ? targetId : state.siteScans[0].id);
  } catch (err) {
    toast("加载全站词库失败：" + err.message);
  }
}

async function openSiteScan(scanId) {
  if (state.siteEventSource) {
    state.siteEventSource.close();
    state.siteEventSource = null;
  }
  state.currentSiteScanId = scanId;
  const sel = document.getElementById("site-scan-select");
  if (sel) sel.value = String(scanId);

  const scan = await api(`/api/site-scans/${scanId}`);
  state.currentSiteScan = scan;
  document.getElementById("site-actions").style.display = "flex";
  document.getElementById("site-empty").style.display = "none";

  const progBox = document.getElementById("site-scan-progress");
  const bodyEl = document.getElementById("site-body");

  if (scan.status === "queued" || scan.status === "running") {
    progBox.style.display = "block";
    bodyEl.style.display = "none";
    updateSiteProgressUI(scan.progress, scan.progress_msg);
    listenSiteScanProgress(scanId);
  } else if (scan.status === "failed") {
    progBox.style.display = "block";
    bodyEl.style.display = "none";
    updateSiteProgressUI(100, `扫描失败：${scan.error_msg || scan.progress_msg}`);
  } else {
    progBox.style.display = "none";
    bodyEl.style.display = "block";
    await loadSiteOptIndex(scanId);
    renderSiteScanSummary(scan);
    await loadSiteKeywords(0);
    if (document.getElementById("tab-site-pages")?.classList.contains("active")) {
      await loadSitePages(0);
    }
    if (document.getElementById("tab-site-optimize")?.classList.contains("active")) {
      await loadCategoryOptimizationView();
    }
  }
}

function onSelectSiteScan() {
  const val = parseInt(document.getElementById("site-scan-select").value, 10);
  if (val) {
    state.siteCategory = "all";
    openSiteScan(val);
  }
}

function updateSiteProgressUI(pct, msg) {
  document.getElementById("site-prog-pct").textContent = `${pct || 0}%`;
  document.getElementById("site-prog-fill").style.width = `${pct || 0}%`;
  document.getElementById("site-prog-msg").textContent = msg || "";
}

function listenSiteScanProgress(scanId) {
  const es = new EventSource(`/api/site-scans/${scanId}/stream`);
  state.siteEventSource = es;
  es.onmessage = async (ev) => {
    try {
      const data = JSON.parse(ev.data);
      updateSiteProgressUI(data.progress, data.message);
      if (data.status === "completed") {
        es.close();
        state.siteEventSource = null;
        toast("全站 SEO 关键词扫描与归类已完成！");
        await loadSiteScans(scanId);
      } else if (data.status === "failed") {
        es.close();
        state.siteEventSource = null;
        toast("全站扫描失败：" + data.message);
      }
    } catch {}
  };
  es.onerror = () => {
    setTimeout(async () => {
      if (state.currentSiteScanId === scanId) {
        try {
          const cur = await api(`/api/site-scans/${scanId}`);
          if (cur.status === "completed") {
            es.close();
            state.siteEventSource = null;
            await loadSiteScans(scanId);
          }
        } catch {}
      }
    }, 2000);
  };
}

document.getElementById("site-scan-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = document.getElementById("btn-start-site-scan");
  const siteUrl = document.getElementById("site-scan-url").value.trim();
  const maxPages = parseInt(document.getElementById("site-scan-max").value, 10) || 1200;
  btn.disabled = true;
  btn.textContent = "正在启动扫描...";
  try {
    const scan = await api("/api/site-scans", {
      method: "POST",
      body: JSON.stringify({ site_url: siteUrl, max_pages: maxPages }),
    });
    state.siteCategory = "all";
    toast(`已启动全站扫描 #${scan.id}，正在高速解析页面...`);
    await loadSiteScans(scan.id);
  } catch (err) {
    toast("启动失败：" + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "🔍 扫描全站 SEO 关键词";
  }
});

function renderSiteScanSummary(scan) {
  const s = scan.summary || {};
  const prio = s.priority_counts || {};
  const iss = s.issue_counts || {};

  document.getElementById("nav-site-kw-count").textContent = String(scan.total_keywords || 0);
  document.getElementById("site-kpi-pages").textContent = `${scan.ok_pages || 0} / ${scan.scanned_pages || 0}`;
  document.getElementById("site-kpi-pages-sub").textContent =
    `Sitemap 原始 ${s.sitemap_raw_count || 0} · 去重 ${s.sitemap_dup_count || 0} · 跳过分页 ${s.skipped_pagination || 0}`;

  document.getElementById("site-kpi-kws").textContent = (scan.total_keywords || 0).toLocaleString();
  document.getElementById("site-kpi-kws-sub").textContent =
    `核心大词 ${prio["核心大词"] || 0} · 业务功能词 ${prio["业务功能词"] || 0} · 语种长尾 ${prio["语种长尾词"] || 0}`;

  const cats = scan.category_stats || [];
  document.getElementById("site-kpi-cats").textContent = String(cats.length);
  document.getElementById("site-kpi-cats-sub").textContent =
    `场景词 ${prio["场景/行业词"] || 0} · 教程词 ${prio["问答/教程词"] || 0} · 待清理 ${prio["泛用/待清理词"] || 0}`;

  document.getElementById("site-kpi-issues").textContent = String(s.pages_with_issues || 0);
  const issueBits = Object.entries(iss)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3)
    .map(([k, v]) => `${k} ${v}`)
    .join(" · ");
  document.getElementById("site-kpi-issues-sub").textContent = issueBits || "全站 TDK 结构良好";

  document.getElementById("site-scan-meta").textContent =
    `${scan.site_url} · 更新于 ${scan.completed_at || scan.created_at}`;

  // Category Cards (with saved optimization score badges)
  const grid = document.getElementById("site-cat-grid");
  const allCard = `
    <button type="button" class="cat-card ${state.siteCategory === "all" ? "active" : ""}" onclick="selectSiteCategory('all')">
      <div class="cat-card-name">全部业务分类</div>
      <div class="cat-card-nums">
        <span><strong>${scan.total_keywords || 0}</strong> 词</span>
        <span>${scan.scanned_pages || 0} 页</span>
      </div>
      <div class="cat-card-bar"><div class="cat-card-bar-fill" style="width:100%"></div></div>
    </button>
  `;
  const catCards = cats
    .map((c) => {
      const optMeta = state.siteOptIndex[c.category];
      const badgeHtml = optMeta
        ? `<span class="cat-opt-badge" title="已生成优化方案">已出方案 ${optMeta.health_score}分</span>`
        : "";
      return `
      <button type="button" class="cat-card ${state.siteCategory === c.category ? "active" : ""}" onclick="selectSiteCategory('${esc(c.category).replace(/'/g, "\\'")}')">
        ${badgeHtml}
        <div class="cat-card-name" title="${esc(c.category)}" style="padding-right:${optMeta ? "76px" : "0"};">${esc(c.category)}</div>
        <div class="cat-card-nums">
          <span><strong>${c.keyword_count}</strong> 词</span>
          <span>${c.page_count} 页 (${c.pct}%)</span>
        </div>
        <div class="cat-card-bar"><div class="cat-card-bar-fill" style="width:${Math.max(4, Math.min(100, c.pct))}%"></div></div>
      </button>
    `;
    })
    .join("");
  grid.innerHTML = allCard + catCards;

  // Render 6+1 SEO Type chips (synced to current category counts if loaded, else scan totals)
  renderSeoTypeStrip(
    state.siteCategory === "all" ? prio : state.siteTypeCounts,
    state.siteCategory === "all" ? (scan.total_keywords || 0) : state.siteCatTotalKws
  );
  updateOptCtaBar();

  // Sync batch category dropdown & add-keyword datalist
  const catList = getSiteCategoryList();
  const batchCatSel = document.getElementById("sk-batch-cat");
  if (batchCatSel) {
    batchCatSel.innerHTML =
      `<option value="">移至分类...</option>` +
      catList.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
  }
  const dl = document.getElementById("site-cat-datalist");
  if (dl) {
    dl.innerHTML = catList.map((c) => `<option value="${esc(c)}"></option>`).join("");
  }
}

function renderSeoTypeStrip(typeCountsMap, totalCount) {
  const typeStrip = document.getElementById("site-type-strip");
  if (!typeStrip) return;
  const curType = state.siteSeoType || "all";
  const counts = typeCountsMap || {};
  const allChip = `<button type="button" class="type-chip ${curType === "all" ? "active" : ""}" onclick="quickFilterSeoType('all')">
    <span>全部词型</span> <strong>${totalCount || 0}</strong>
  </button>`;
  const typeChips = SITE_PRIORITIES.map((t) => {
    const meta = SEO_TYPE_META[t] || {};
    const cnt = counts[t] || 0;
    const isNoise = t === "泛用/待清理词";
    return `<button type="button" class="type-chip ${isNoise ? "noise" : ""} ${curType === t ? "active" : ""}" title="${esc(meta.tip || "")}" onclick="quickFilterSeoType('${esc(t)}')">
      <span>${esc(t)}</span>
      <span class="type-chip-sub">${esc(meta.short || "")}</span>
      <strong>${cnt}</strong>
    </button>`;
  }).join("");
  typeStrip.innerHTML = allChip + typeChips;
}

function selectSiteCategory(cat) {
  state.siteCategory = cat;
  renderSiteScanSummary(state.currentSiteScan);
  loadSiteKeywords(0);
  if (document.getElementById("tab-site-pages")?.classList.contains("active")) {
    loadSitePages(0);
  }
  if (document.getElementById("tab-site-optimize")?.classList.contains("active")) {
    loadCategoryOptimizationView();
  }
}

function quickFilterSeoType(seoType) {
  state.siteSeoType = seoType || "all";
  loadSiteKeywords(0);
}

function debouncedLoadSiteKeywords() {
  clearTimeout(state.siteKwDebounce);
  state.siteKwDebounce = setTimeout(() => loadSiteKeywords(0), 220);
}

function debouncedLoadSitePages() {
  clearTimeout(state.sitePageDebounce);
  state.sitePageDebounce = setTimeout(() => loadSitePages(0), 220);
}

function updateSiteBatchBar() {
  const n = state.siteSelectedIds.size;
  const bar = document.getElementById("site-kw-batch-bar");
  const label = document.getElementById("sk-selected-count");
  if (n > 0) {
    bar.classList.add("show");
    label.textContent = `已选 ${n} 个词`;
  } else {
    bar.classList.remove("show");
  }
}

function toggleSiteKwCheck(id, checked) {
  if (checked) state.siteSelectedIds.add(id);
  else state.siteSelectedIds.delete(id);
  updateSiteBatchBar();
}

function toggleAllSiteKwChecks(checked) {
  state.siteSelectedIds.clear();
  document.querySelectorAll(".sk-row-chk").forEach((el) => {
    el.checked = checked;
    if (checked) state.siteSelectedIds.add(parseInt(el.dataset.id, 10));
  });
  updateSiteBatchBar();
}

function renderSourcePills(sourcesStr) {
  const map = {
    meta_kw: ["Meta", "src-meta"],
    title: ["Title", "src-title"],
    h1: ["H1", "src-h1"],
    manual: ["手动", "src-manual"],
  };
  return String(sourcesStr || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)
    .map((s) => {
      const [lbl, cls] = map[s] || [s, "src-meta"];
      return `<span class="src-pill ${cls}">${lbl}</span>`;
    })
    .join("");
}

async function loadSiteKeywords(offset = 0) {
  if (!state.currentSiteScanId) return;
  state.siteKwOffset = Math.max(0, offset);
  state.siteSelectedIds.clear();
  const checkAll = document.getElementById("sk-check-all");
  if (checkAll) checkAll.checked = false;
  updateSiteBatchBar();

  const params = new URLSearchParams({
    category: state.siteCategory || "all",
    source: document.getElementById("sk-source").value,
    priority: state.siteSeoType || "all",
    status: document.getElementById("sk-status").value,
    search: document.getElementById("sk-search").value.trim(),
    sort_by: document.getElementById("sk-sort").value,
    limit: String(state.siteKwPageSize),
    offset: String(state.siteKwOffset),
  });

  const res = await api(`/api/site-scans/${state.currentSiteScanId}/keywords?${params}`);
  state.siteKwTotal = res.total || 0;
  state.siteTypeCounts = res.type_counts || {};
  state.siteCatTotalKws = res.cat_total ?? state.siteKwTotal;
  state.siteKwCache = res.items || [];
  renderSeoTypeStrip(state.siteTypeCounts, state.siteCatTotalKws);
  document.getElementById("sk-total-label").textContent =
    `共 ${state.siteKwTotal} 条（分类：${state.siteCategory === "all" ? "全部" : state.siteCategory}${state.siteSeoType !== "all" ? " · " + state.siteSeoType : ""}）`;

  const catList = getSiteCategoryList();
  const tbody = document.getElementById("sk-tbody");
  if (state.siteKwCache.length === 0) {
    tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:var(--text-muted);padding:26px;">当前筛选条件下暂无关键词</td></tr>`;
  } else {
    tbody.innerHTML = state.siteKwCache
      .map((k, idx) => {
        const catOpts = Array.from(new Set([...catList, k.category]))
          .map((c) => `<option value="${esc(c)}" ${c === k.category ? "selected" : ""}>${esc(c)}</option>`)
          .join("");
        const prioOpts = SITE_PRIORITIES.map(
          (p) => `<option value="${p}" ${p === k.priority ? "selected" : ""}>${p}</option>`
        ).join("");
        const stOpts = SITE_STATUSES.map(
          (st) => `<option value="${st}" ${st === k.status ? "selected" : ""}>${st}</option>`
        ).join("");
        const firstUrl = (k.sample_urls && k.sample_urls[0] && k.sample_urls[0].url) || "";
        return `
          <tr>
            <td><input type="checkbox" class="sk-row-chk" data-id="${k.id}" onchange="toggleSiteKwCheck(${k.id}, this.checked)" /></td>
            <td>
              <strong>${esc(k.keyword)}</strong>
              ${k.is_manual ? '<span class="src-pill src-manual" style="margin-left:4px;">手动</span>' : ""}
            </td>
            <td>
              <select class="inline-select" onchange="updateSiteKwInline(${k.id}, {category: this.value})">
                ${catOpts}
              </select>
            </td>
            <td style="font-size:12px;color:var(--text-muted);">${esc(k.sub_category || "-")}</td>
            <td>
              <select class="inline-select" onchange="updateSiteKwInline(${k.id}, {priority: this.value})">
                ${prioOpts}
              </select>
            </td>
            <td>
              <select class="inline-select ${statusSelectClass(k.status)}" onchange="this.className='inline-select '+statusSelectClass(this.value);updateSiteKwInline(${k.id}, {status: this.value})">
                ${stOpts}
              </select>
            </td>
            <td>${renderSourcePills(k.sources)}</td>
            <td>
              <button type="button" class="btn btn-secondary btn-sm" style="padding:3px 8px;font-size:12px;" onclick="showSiteKwUrls(${idx})">
                ${k.page_count} 页 ↗
              </button>
            </td>
            <td>
              <input type="text" class="inline-note" value="${esc(k.notes || "")}" placeholder="点击加备注"
                onblur="if(this.value !== this.defaultValue){this.defaultValue=this.value;updateSiteKwInline(${k.id}, {notes: this.value});}" />
            </td>
            <td>
              <button type="button" class="btn btn-secondary btn-sm" style="padding:3px 8px;font-size:12px;"
                onclick="sendSingleToNewTask('${esc(k.keyword).replace(/'/g, "\\'")}', '${esc(firstUrl).replace(/'/g, "\\'")}')">
                对比竞品
              </button>
            </td>
          </tr>
        `;
      })
      .join("");
  }

  const pageNum = Math.floor(state.siteKwOffset / state.siteKwPageSize) + 1;
  const totalPages = Math.max(1, Math.ceil(state.siteKwTotal / state.siteKwPageSize));
  document.getElementById("sk-pager-info").textContent =
    `第 ${pageNum} / ${totalPages} 页 · 共 ${state.siteKwTotal} 个关键词`;
  document.getElementById("sk-prev-btn").disabled = state.siteKwOffset <= 0;
  document.getElementById("sk-next-btn").disabled = state.siteKwOffset + state.siteKwPageSize >= state.siteKwTotal;
}

function pageSiteKeywords(dir) {
  const next = state.siteKwOffset + dir * state.siteKwPageSize;
  if (next < 0 || next >= state.siteKwTotal) return;
  loadSiteKeywords(next);
}

async function updateSiteKwInline(kwId, payload) {
  try {
    const res = await api(`/api/site-keywords/${kwId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    if (res.scan) {
      state.currentSiteScan = res.scan;
      renderSiteScanSummary(res.scan);
    }
    toast("已保存修改");
  } catch (err) {
    toast("更新失败：" + err.message);
  }
}

async function applyBatchSiteKw(mode) {
  const ids = Array.from(state.siteSelectedIds);
  if (ids.length === 0) return;

  if (mode === "delete") {
    if (!confirm(`确定删除选中的 ${ids.length} 个关键词吗？`)) return;
    try {
      const res = await api("/api/site-keywords/batch", {
        method: "POST",
        body: JSON.stringify({ ids, action: "delete" }),
      });
      if (res.scan) {
        state.currentSiteScan = res.scan;
        renderSiteScanSummary(res.scan);
      }
      toast(`已删除 ${res.affected} 个关键词`);
      await loadSiteKeywords(state.siteKwOffset);
    } catch (err) {
      toast("删除失败：" + err.message);
    }
    return;
  }

  const payload = { ids, action: "update" };
  if (mode === "category") {
    const custom = document.getElementById("sk-batch-custom-cat").value.trim();
    const sel = document.getElementById("sk-batch-cat").value;
    const targetCat = custom || sel;
    if (!targetCat) return toast("请选择目标分类或输入新分类名");
    payload.category = targetCat;
  } else {
    const prio = document.getElementById("sk-batch-priority").value;
    const st = document.getElementById("sk-batch-status").value;
    if (!prio && !st) return toast("请至少选择词级或管理状态");
    if (prio) payload.priority = prio;
    if (st) payload.status = st;
  }

  try {
    const res = await api("/api/site-keywords/batch", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (res.scan) {
      state.currentSiteScan = res.scan;
      renderSiteScanSummary(res.scan);
    }
    document.getElementById("sk-batch-custom-cat").value = "";
    toast(`已批量更新 ${res.affected} 个关键词`);
    await loadSiteKeywords(state.siteKwOffset);
  } catch (err) {
    toast("批量更新失败：" + err.message);
  }
}

function showSiteKwUrls(idx) {
  const k = state.siteKwCache[idx];
  if (!k) return;
  document.getElementById("site-urls-modal-title").textContent =
    `「${k.keyword}」分布页面（共 ${k.page_count} 页）`;
  const urls = k.sample_urls || [];
  const body = document.getElementById("site-urls-modal-body");
  if (urls.length === 0) {
    body.innerHTML = `<p style="color:var(--text-muted);">该词暂无关联页面 URL（手动规划词）。</p>`;
  } else {
    body.innerHTML =
      urls
        .map(
          (u) => `
          <div style="padding:10px 0;border-bottom:1px solid var(--border);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <a href="${esc(u.url)}" target="_blank" style="color:var(--primary);font-weight:600;font-size:13px;word-break:break-all;">${esc(u.url)}</a>
              <div>${renderSourcePills((u.sources || []).join(","))}</div>
            </div>
            <div style="font-size:12px;color:var(--text-muted);margin-top:3px;">
              [${esc(u.category || k.category)}] ${esc(u.title || "")}
            </div>
          </div>
        `
        )
        .join("") +
      (k.page_count > urls.length
        ? `<p style="font-size:12px;color:var(--text-muted);margin-top:10px;">仅展示前 ${urls.length} 个示例页面，完整明细可导出 Excel 查看。</p>`
        : "");
  }
  document.getElementById("site-urls-modal").classList.add("show");
}

function openAddSiteKwModal() {
  if (!state.currentSiteScanId) return toast("请先完成一次全站扫描");
  document.getElementById("add-sk-kw").value = "";
  document.getElementById("add-sk-cat").value =
    state.siteCategory !== "all" ? state.siteCategory : "视频翻译与AI视频";
  document.getElementById("add-sk-sub").value = "";
  document.getElementById("add-sk-url").value = "";
  document.getElementById("add-sk-notes").value = "";
  document.getElementById("site-add-kw-modal").classList.add("show");
}

document.getElementById("site-add-kw-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.currentSiteScanId) return;
  try {
    const res = await api(`/api/site-scans/${state.currentSiteScanId}/keywords`, {
      method: "POST",
      body: JSON.stringify({
        keyword: document.getElementById("add-sk-kw").value.trim(),
        category: document.getElementById("add-sk-cat").value.trim(),
        sub_category: document.getElementById("add-sk-sub").value.trim() || "手动归类",
        priority: document.getElementById("add-sk-prio").value,
        status: document.getElementById("add-sk-status").value,
        target_url: document.getElementById("add-sk-url").value.trim(),
        notes: document.getElementById("add-sk-notes").value.trim(),
      }),
    });
    if (res.scan) {
      state.currentSiteScan = res.scan;
      renderSiteScanSummary(res.scan);
    }
    closeModal("site-add-kw-modal");
    toast("已新增关键词并归类！");
    await loadSiteKeywords(0);
  } catch (err) {
    toast("新增失败：" + err.message);
  }
});

async function loadSitePages(offset = 0) {
  if (!state.currentSiteScanId) return;
  state.sitePageOffset = Math.max(0, offset);
  const params = new URLSearchParams({
    category: state.siteCategory || "all",
    issue: document.getElementById("sp-issue").value,
    search: document.getElementById("sp-search").value.trim(),
    limit: String(state.sitePageSize),
    offset: String(state.sitePageOffset),
  });
  const res = await api(`/api/site-scans/${state.currentSiteScanId}/pages?${params}`);
  state.sitePageTotal = res.total || 0;
  const items = res.items || [];
  document.getElementById("sp-total-label").textContent =
    `共 ${state.sitePageTotal} 页（分类：${state.siteCategory === "all" ? "全部" : state.siteCategory}）`;

  const tbody = document.getElementById("sp-tbody");
  if (items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:26px;">当前筛选条件下暂无页面</td></tr>`;
  } else {
    tbody.innerHTML = items
      .map((p) => {
        const kws = String(p.meta_keywords || "")
          .split(/[,，、;；|｜]+/)
          .map((s) => s.trim())
          .filter(Boolean);
        const kwHtml = kws.length
          ? kws.slice(0, 8).map((k) => `<span class="kw-chip">${esc(k)}</span>`).join("") +
            (kws.length > 8 ? `<span class="kw-chip">+${kws.length - 8}</span>` : "")
          : `<span style="color:var(--red);font-size:12px;">（未填 Meta Keywords）</span>`;
        const issHtml = (p.issues || []).length
          ? p.issues.map((i) => `<span class="badge ${p.http_status !== "200" ? "badge-red" : "badge-amber"}" style="margin:2px 2px 0 0;">${esc(i)}</span>`).join("")
          : `<span class="badge badge-green">健康</span>`;
        const stBadge = p.http_status === "200" ? "badge-green" : "badge-red";
        const seedKws = (kws.slice(0, 4).join(", ") || p.h1 || p.title || "").slice(0, 80);
        return `
          <tr>
            <td>
              <div style="font-weight:600;font-size:12.5px;">${esc(p.category)}</div>
              <div style="font-size:11.5px;color:var(--text-muted);">${esc(p.sub_category || "")}</div>
            </td>
            <td style="max-width:230px;word-break:break-all;">
              <a href="${esc(p.url)}" target="_blank" style="color:var(--primary);font-size:12.5px;">${esc(p.path)}</a>
            </td>
            <td><span class="badge ${stBadge}">${esc(p.http_status)}</span></td>
            <td style="max-width:240px;font-size:12.5px;">${esc(p.title || "—")}</td>
            <td style="max-width:280px;">${kwHtml}</td>
            <td style="max-width:190px;font-size:12.5px;">${esc(p.h1 || "—")}</td>
            <td>${issHtml}</td>
            <td>
              <button type="button" class="btn btn-secondary btn-sm" style="padding:3px 8px;font-size:12px;"
                onclick="sendSingleToNewTask('${esc(seedKws).replace(/'/g, "\\'")}', '${esc(p.url).replace(/'/g, "\\'")}')">
                竞品对比
              </button>
            </td>
          </tr>
        `;
      })
      .join("");
  }

  const pageNum = Math.floor(state.sitePageOffset / state.sitePageSize) + 1;
  const totalPages = Math.max(1, Math.ceil(state.sitePageTotal / state.sitePageSize));
  document.getElementById("sp-pager-info").textContent =
    `第 ${pageNum} / ${totalPages} 页 · 共 ${state.sitePageTotal} 个页面`;
  document.getElementById("sp-prev-btn").disabled = state.sitePageOffset <= 0;
  document.getElementById("sp-next-btn").disabled = state.sitePageOffset + state.sitePageSize >= state.sitePageTotal;
}

function pageSitePages(dir) {
  const next = state.sitePageOffset + dir * state.sitePageSize;
  if (next < 0 || next >= state.sitePageTotal) return;
  loadSitePages(next);
}

function copyFilteredSiteKeywords() {
  const kws = state.siteKwCache.map((k) => k.keyword);
  if (!kws.length) return toast("当前列表没有可复制的关键词");
  navigator.clipboard.writeText(kws.join("\n"));
  toast(`已复制当前页 ${kws.length} 个 SEO 关键词到剪贴板`);
}

function sendSingleToNewTask(keywordsText, targetUrl) {
  document.getElementById("f-name").value = `主站专项对比 - ${keywordsText.split(",")[0].trim().slice(0, 20)}`;
  document.getElementById("f-url").value = targetUrl || "";
  document.getElementById("f-keywords").value = keywordsText;
  switchView("new-task");
  toast("已带入核心词与目标页 URL，可直接开始全网竞品抓取");
}

function sendSelectedSiteKwsToNewTask() {
  const chosen = state.siteKwCache.filter((k) => state.siteSelectedIds.has(k.id));
  if (!chosen.length) return toast("请先勾选关键词");
  const kws = chosen.slice(0, 6).map((k) => k.keyword);
  const firstUrl = (chosen[0].sample_urls && chosen[0].sample_urls[0] && chosen[0].sample_urls[0].url) || "";
  sendSingleToNewTask(kws.join(", "), firstUrl);
}

function exportSiteScanExcel() {
  if (!state.currentSiteScanId) return;
  window.location.href = `/api/site-scans/${state.currentSiteScanId}/export/excel`;
}

async function deleteCurrentSiteScan() {
  if (!state.currentSiteScanId) return;
  if (!confirm(`确定删除全站扫描快照 #${state.currentSiteScanId} 及其词库吗？`)) return;
  await api(`/api/site-scans/${state.currentSiteScanId}`, { method: "DELETE" });
  state.currentSiteScanId = null;
  toast("快照已删除");
  await loadSiteScans();
}

// ---------------- One-Click Category SEO Optimization & Replacement Advisor ----------------
async function loadSiteOptIndex(scanId) {
  try {
    const res = await api(`/api/site-scans/${scanId}/optimizations`);
    const map = {};
    (res.items || []).forEach((it) => {
      map[it.category] = it;
    });
    state.siteOptIndex = map;
  } catch {
    state.siteOptIndex = {};
  }
}

function getOptTargetCategory() {
  if (state.siteCategory && state.siteCategory !== "all") return state.siteCategory;
  return "";
}

function updateOptCtaBar() {
  const cat = getOptTargetCategory();
  const titleEl = document.getElementById("opt-cta-title");
  const descEl = document.getElementById("opt-cta-desc");
  const btn = document.getElementById("btn-run-cat-opt");
  const regenBtn = document.getElementById("btn-regen-cat-opt");
  if (!btn || !titleEl) return;

  if (!cat) {
    titleEl.textContent = "✦ 请先点击上方任意一个业务分类卡片，再一键生成优化替换建议";
    descEl.textContent = "例如点选「格式转换工具」「视频翻译与AI视频」或「文档与PDF翻译」，系统将输出旧词换新词与逐页新标题。";
    btn.textContent = "↑ 请先点选上方业务分类";
    btn.className = "btn btn-secondary";
    if (regenBtn) regenBtn.style.display = "none";
    return;
  }

  const catObj = (state.currentSiteScan?.category_stats || []).find((c) => c.category === cat);
  const optMeta = state.siteOptIndex[cat];
  const statHint = catObj ? `（${catObj.keyword_count} 词 · ${catObj.page_count} 页）` : "";
  if (optMeta) {
    titleEl.textContent = `✦ 当前已选「${cat}」${statHint} — 已生成优化方案（健康分 ${optMeta.health_score} 分）`;
    descEl.textContent = `方案生成于 ${optMeta.updated_at || ""}，可直接查看「旧词→新词替换清单」「逐页新 TDK」或导出改版单。`;
    btn.textContent = `✦ 查看「${cat}」优化替换方案`;
    btn.className = "btn btn-success";
    if (regenBtn) regenBtn.style.display = "inline-flex";
  } else {
    titleEl.textContent = `✦ 当前已选「${cat}」${statHint} — 可一键生成「旧词 → 新词」替换与 TDK 改版建议`;
    descEl.textContent = "系统将自动拉取百度/Bing/360 真实热搜缺口词 + 调用大模型，约 15~25 秒输出可直接照改的方案。";
    btn.textContent = `✦ 一键生成「${cat}」优化替换建议`;
    btn.className = "btn btn-primary";
    if (regenBtn) regenBtn.style.display = "none";
  }
}

async function loadCategoryOptimizationView() {
  if (!state.currentSiteScanId) return;
  const cat = getOptTargetCategory();
  const container = document.getElementById("site-opt-container");
  if (!cat) {
    const savedList = Object.values(state.siteOptIndex || {});
    const quickPills = (state.currentSiteScan?.category_stats || [])
      .map((c) => {
        const has = state.siteOptIndex[c.category];
        return `<button type="button" class="btn ${has ? "btn-success" : "btn-secondary"} btn-sm" onclick="selectSiteCategory('${esc(c.category).replace(/'/g, "\\'")}')">
          ${esc(c.category)}${has ? ` (${has.health_score}分)` : ""}
        </button>`;
      })
      .join("");
    container.innerHTML = `
      <div class="empty-state">
        <h3>请先选择一个具体业务分类</h3>
        <p style="margin-bottom:14px;">你当前选中了「全部业务分类」。请点击上方（或下方）任意一个具体分类卡片，即可查看或一键生成该分类的优化替换方案${savedList.length ? `（已有 ${savedList.length} 个分类生成完毕）` : ""}：</p>
        <div class="btn-group" style="justify-content:center;">${quickPills}</div>
      </div>
    `;
    return;
  }
  try {
    const res = await api(
      `/api/site-scans/${state.currentSiteScanId}/optimize?category=${encodeURIComponent(cat)}`
    );
    if (res.exists && res.item) {
      state.currentOptRecord = res.item;
      renderCategoryOptimizationReport(res.item);
    } else {
      state.currentOptRecord = null;
      container.innerHTML = `
        <div class="empty-state">
          <h3>尚未为「${esc(cat)}」生成 SEO 优化替换建议</h3>
          <p style="margin-bottom:14px;">点击下方按钮，系统将实时抓取百度/Bing/360 热搜词并结合 DeepSeek 大模型，输出可直接复制的「旧词→新词替换表」与逐页 TDK 改写方案（约 15~25 秒）。</p>
          <button type="button" class="btn btn-primary" onclick="generateCategoryOptimization(true)">✦ 立即生成「${esc(cat)}」优化替换建议</button>
        </div>
      `;
    }
  } catch (err) {
    container.innerHTML = `<div class="empty-state"><p style="color:var(--red);">加载失败：${esc(err.message)}</p></div>`;
  }
}

async function generateCategoryOptimization(forceRegen = false) {
  if (!state.currentSiteScanId) return toast("请先完成一次全站扫描");
  const cat = getOptTargetCategory();
  if (!cat) {
    toast("请先点击上方任意一个业务分类卡片（如「格式转换工具」「视频翻译与AI视频」）");
    const grid = document.getElementById("site-cat-grid");
    if (grid) grid.scrollIntoView({ behavior: "smooth", block: "center" });
    return;
  }

  // Switch to optimization tab immediately
  const optTabBtn = document.querySelector('#site-tabs-card [data-tab="tab-site-optimize"]');
  if (optTabBtn && !optTabBtn.classList.contains("active")) {
    optTabBtn.click();
  }

  // If already generated and user clicked view (not forceRegen), show saved report immediately
  if (!forceRegen && state.siteOptIndex[cat]) {
    await loadCategoryOptimizationView();
    return;
  }

  const btn = document.getElementById("btn-run-cat-opt");
  const container = document.getElementById("site-opt-container");
  btn.disabled = true;
  btn.textContent = `正在分析「${cat}」...`;
  container.innerHTML = `
    <div class="empty-state" style="padding:36px 20px;">
      <h3>✦ 正在为「${esc(cat)}」生成 SEO 优化与替换建议...</h3>
      <p style="margin-top:8px;">① 分析 6 大 SEO 词型健康度 → ② 实时拉取百度/Bing/360 真实热搜缺口词 → ③ 调用大模型编写逐页新旧替换方案（约 15~25 秒）</p>
    </div>
  `;

  try {
    const res = await api(`/api/site-scans/${state.currentSiteScanId}/optimize`, {
      method: "POST",
      body: JSON.stringify({ category: cat, fetch_market_hot: true }),
    });
    state.currentOptRecord = res.item;
    await loadSiteOptIndex(state.currentSiteScanId);
    renderSiteScanSummary(state.currentSiteScan);
    renderCategoryOptimizationReport(res.item);
    toast(`「${cat}」SEO 优化替换建议已生成！`);
  } catch (err) {
    container.innerHTML = `<div class="empty-state"><p style="color:var(--red);">生成失败：${esc(err.message)}</p></div>`;
    toast("生成失败：" + err.message);
  } finally {
    btn.disabled = false;
    updateOptCtaBar();
  }
}

function copyTextQuick(text, label = "内容") {
  navigator.clipboard.writeText(text || "");
  toast(`已复制${label}到剪贴板`);
}

function copyOptTdkCard(idx) {
  const p = (state.currentOptRecord?.report?.page_tdk_rewrites || [])[idx];
  if (!p) return;
  const text = [
    `URL: ${p.url || ""}`,
    `Title: ${p.suggested_title || ""}`,
    `Meta Keywords: ${p.suggested_keywords || ""}`,
    `Meta Description: ${p.suggested_description || ""}`,
    `H1: ${p.suggested_h1 || ""}`,
  ].join("\n");
  copyTextQuick(text, "整页新 TDK");
}

async function applyRecommendedAddsToInventory() {
  const rec = state.currentOptRecord;
  if (!rec || !rec.report || !(rec.report.add_list || []).length) {
    return toast("暂无可导入的新增建议词");
  }
  try {
    const res = await api(`/api/site-scans/${state.currentSiteScanId}/optimize/apply-adds`, {
      method: "POST",
      body: JSON.stringify({
        category: rec.category,
        items: rec.report.add_list,
      }),
    });
    if (res.scan) {
      state.currentSiteScan = res.scan;
      renderSiteScanSummary(res.scan);
    }
    toast(`已将 ${res.added} 个建议高价值词写入「${rec.category}」词库（状态：规划待上线）！`);
  } catch (err) {
    toast("写入失败：" + err.message);
  }
}

function exportCategoryOptExcel() {
  const rec = state.currentOptRecord;
  if (!rec) return;
  window.location.href = `/api/site-scans/${state.currentSiteScanId}/optimize/export/excel?category=${encodeURIComponent(rec.category)}`;
}

function renderCategoryOptimizationReport(rec) {
  const r = rec.report || {};
  const cat = rec.category || r.category || "";
  const score = r.health_score ?? rec.health_score ?? 0;
  const scoreColor = score >= 80 ? "#34d399" : score >= 60 ? "#fbbf24" : "#f87171";

  const typeCardsHtml = (r.keyword_type_advice || [])
    .map((t) => {
      const isBad = /不足|偏少|清理|调整|缺/.test(t.status || "");
      const badgeCls = isBad ? "badge-amber" : "badge-green";
      return `
        <div class="opt-type-card">
          <div class="opt-type-card-top">
            <span>${esc(t.type)} <small style="color:var(--primary);">(${t.count ?? 0}词 · ${t.pct ?? 0}%)</small></span>
            <span class="badge ${badgeCls}">${esc(t.status || "正常")}</span>
          </div>
          <p>${esc(t.tip || "")}</p>
        </div>
      `;
    })
    .join("");

  const replaceRowsHtml = (r.replace_list || [])
    .map(
      (item, idx) => `
      <tr>
        <td>${idx + 1}</td>
        <td><span class="badge badge-red" style="font-size:12px;">${esc(item.old_keyword)}</span></td>
        <td><span class="badge badge-green" style="font-size:12px;">${esc(item.new_keyword)}</span></td>
        <td><span class="src-pill src-meta">${esc(item.keyword_type || "业务功能词")}</span></td>
        <td><span class="badge ${(item.priority || "").includes("P0") ? "badge-red" : "badge-amber"}">${esc(item.priority || "P1")}</span></td>
        <td style="max-width:210px;word-break:break-all;font-size:12px;">
          ${item.target_url ? `<a href="${esc(item.target_url)}" target="_blank" style="color:var(--primary);">${esc(item.target_url.replace(/^https?:\/\/[^/]+/, "") || "/")}</a>` : "—"}
        </td>
        <td style="font-size:12.5px;">${esc(item.reason || "")}</td>
        <td>
          <button type="button" class="btn btn-secondary btn-sm" style="padding:3px 8px;font-size:11.5px;"
            onclick="copyTextQuick('${esc(item.new_keyword).replace(/'/g, "\\'")}', '建议新词')">复制新词</button>
        </td>
      </tr>
    `
    )
    .join("");

  const addRowsHtml = (r.add_list || [])
    .map(
      (item, idx) => `
      <tr>
        <td>${idx + 1}</td>
        <td><strong>${esc(item.keyword)}</strong></td>
        <td><span class="src-pill src-title">${esc(item.keyword_type || "业务功能词")}</span></td>
        <td><span class="badge ${(item.priority || "").includes("P0") ? "badge-red" : "badge-amber"}">${esc(item.priority || "P1")}</span></td>
        <td style="font-size:12px;">${esc(item.placement || "Title + Meta")}</td>
        <td style="max-width:210px;word-break:break-all;font-size:12px;">
          ${(item.recommended_url || "").startsWith("http")
            ? `<a href="${esc(item.recommended_url)}" target="_blank" style="color:var(--primary);">${esc(item.recommended_url.replace(/^https?:\/\/[^/]+/, "") || "/")}</a>`
            : esc(item.recommended_url || "—")}
        </td>
        <td style="font-size:12.5px;">${esc(item.reason || "")}</td>
      </tr>
    `
    )
    .join("");

  const tdkCardsHtml = (r.page_tdk_rewrites || [])
    .map(
      (p, idx) => `
      <div class="tdk-rewrite-card">
        <div class="tdk-rewrite-head">
          <div>
            <strong>页面 #${idx + 1}：</strong>
            <a href="${esc(p.url)}" target="_blank" style="color:var(--primary);font-weight:600;font-size:13px;">${esc(p.url)}</a>
            <span class="badge badge-amber" style="margin-left:8px;">${esc(p.issue || "建议优化")}</span>
          </div>
          <div class="btn-group">
            <button type="button" class="btn btn-secondary btn-sm" onclick="copyOptTdkCard(${idx})">📋 一键复制整页新 TDK</button>
          </div>
        </div>
        <div class="diff-box">
          <div class="diff-old">
            <div class="diff-tag"><span>❌ 当前线上 TDK</span></div>
            <div style="margin-bottom:6px;"><strong>Title：</strong>${esc(p.current_title || "（空）")}</div>
            <div><strong>Keywords：</strong>${esc(p.current_keywords || "（未填写）")}</div>
          </div>
          <div class="diff-new">
            <div class="diff-tag"><span>✅ 建议替换后 TDK（直接照抄上线）</span></div>
            <div style="margin-bottom:5px;"><strong>Title：</strong>${esc(p.suggested_title || "")}</div>
            <div style="margin-bottom:5px;"><strong>Keywords：</strong>${esc(p.suggested_keywords || "")}</div>
            <div style="margin-bottom:5px;"><strong>Description：</strong>${esc(p.suggested_description || "")}</div>
            <div><strong>H1：</strong>${esc(p.suggested_h1 || "")}</div>
          </div>
        </div>
        <div style="font-size:12.5px;color:#475569;">💡 <strong>改写理由：</strong>${esc(p.reason || "")}</div>
      </div>
    `
    )
    .join("");

  const checklistHtml = (r.action_checklist || [])
    .map((step) => `<li style="margin-bottom:6px;font-size:13px;">${esc(step)}</li>`)
    .join("");

  const marketHotHtml = (r.market_gaps || []).length
    ? `
      <div style="margin-top:12px;padding:12px 14px;background:#f8fafc;border:1px solid var(--border);border-radius:9px;">
        <div style="font-size:12.5px;font-weight:700;margin-bottom:6px;color:#334155;">
          🔍 刚从百度/Bing/360 实时抓到的「用户真正在搜、本分类未覆盖」热词（词根：${esc((r.market_seeds || []).join("、"))}）：
        </div>
        <div>
          ${(r.market_gaps || [])
            .slice(0, 20)
            .map((g) => `<span class="kw-chip"><strong>${esc(g.keyword)}</strong> · ${esc(g.keyword_type)}</span>`)
            .join("")}
        </div>
      </div>
    `
    : "";

  document.getElementById("site-opt-container").innerHTML = `
    <div class="opt-banner">
      <div class="opt-score-ring" style="border-color:${scoreColor};">
        <strong style="color:${scoreColor};">${score}</strong>
        <span>SEO 健康分</span>
      </div>
      <div style="flex:1;min-width:260px;">
        <div style="font-size:16px;font-weight:700;margin-bottom:6px;">
          「${esc(cat)}」一键 SEO 诊断与替换方案
          <span style="font-size:12px;font-weight:500;color:#93c5fd;margin-left:8px;">引擎：${esc(r.model || rec.model || "")} · 更新于 ${esc(rec.updated_at || "")}</span>
        </div>
        <div style="font-size:13.5px;line-height:1.6;color:#e2e8f0;">${esc(r.diagnosis_summary || "")}</div>
        ${r.llm_error ? `<div style="font-size:12px;color:#fca5a5;margin-top:4px;">注：大模型调用异常已自动回退规则引擎（${esc(r.llm_error)}）</div>` : ""}
      </div>
      <div class="btn-group">
        <button type="button" class="btn btn-success btn-sm" onclick="exportCategoryOptExcel()">⬇ 导出本分类改版单 Excel</button>
        <button type="button" class="btn btn-secondary btn-sm" onclick="generateCategoryOptimization(true)">↻ 重新生成</button>
      </div>
    </div>

    <div class="opt-section-title"><span>① 6 大 SEO 词型结构诊断（一看就懂哪里缺词、哪里冗余）</span></div>
    <div class="opt-type-grid">${typeCardsHtml}</div>

    <div class="opt-section-title">
      <span>② 🔴 旧词替换清单（删掉错位/泛用词 → 换成精准转化词）</span>
      <span style="font-size:12px;font-weight:500;color:var(--text-muted);">共 ${(r.replace_list || []).length} 条替换建议</span>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>原旧词（建议删/换）</th>
            <th>建议替换为新词</th>
            <th>新词 SEO 词型</th>
            <th>优先级</th>
            <th>对应页面</th>
            <th>替换理由（大白话）</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>${replaceRowsHtml || '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:18px;">暂无旧词替换项</td></tr>'}</tbody>
      </table>
    </div>

    <div class="opt-section-title">
      <span>③ 🟡 缺失高价值词补齐清单（优先融入业务功能词 / 长尾词 / 教程词）</span>
      <div class="btn-group">
        <button type="button" class="btn btn-primary btn-sm" onclick="applyRecommendedAddsToInventory()">＋ 一键全部加入本分类待上线词库</button>
      </div>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>建议新增词</th>
            <th>SEO 词型</th>
            <th>优先级</th>
            <th>建议摆放位置</th>
            <th>建议承载页</th>
            <th>流量价值说明</th>
          </tr>
        </thead>
        <tbody>${addRowsHtml || '<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:18px;">暂无新增词项</td></tr>'}</tbody>
      </table>
    </div>
    ${marketHotHtml}

    <div class="opt-section-title">
      <span>④ 🟢 逐页 TDK 修改前后对照表（开发/运营直接照抄替换）</span>
      <span style="font-size:12px;font-weight:500;color:var(--text-muted);">共 ${(r.page_tdk_rewrites || []).length} 个重点改写页面</span>
    </div>
    ${tdkCardsHtml || '<p style="color:var(--text-muted);font-size:13px;">本分类暂无紧急 TDK 改写页。</p>'}

    ${checklistHtml ? `
      <div class="opt-section-title"><span>⑤ 落地执行 3 步走</span></div>
      <div style="background:#f8fafc;border:1px solid var(--border);border-radius:10px;padding:14px 20px;">
        <ol style="padding-left:18px;color:#1e293b;">${checklistHtml}</ol>
      </div>
    ` : ""}
  `;
}

// ---------------- Auth User Badge, Logout & Change Password ----------------
async function loadCurrentUser() {
  try {
    const me = await api("/api/auth/me");
    if (!me.authenticated) {
      window.location.href = "/login";
      return;
    }
    const nameEl = document.getElementById("current-username");
    const avEl = document.getElementById("user-avatar");
    if (nameEl) nameEl.textContent = me.username || "已登录";
    if (avEl) avEl.textContent = (me.username || "U").slice(0, 1).toUpperCase();
  } catch {}
}

async function logoutUser() {
  try {
    await fetch("/api/auth/logout", { method: "POST" });
  } catch {}
  window.location.href = "/login";
}

function openChangePwModal() {
  document.getElementById("cp-old").value = "";
  document.getElementById("cp-new").value = "";
  document.getElementById("cp-confirm").value = "";
  document.getElementById("change-pw-modal").classList.add("show");
}

document.getElementById("change-pw-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const oldPw = document.getElementById("cp-old").value;
  const newPw = document.getElementById("cp-new").value;
  const confirmPw = document.getElementById("cp-confirm").value;
  if (newPw.length < 6) return toast("新密码至少需要 6 位");
  if (newPw !== confirmPw) return toast("两次输入的新密码不一致");
  try {
    await api("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ old_password: oldPw, new_password: newPw }),
    });
    closeModal("change-pw-modal");
    toast("密码修改成功！");
  } catch (err) {
    toast("修改失败：" + err.message);
  }
});

// Init
(async function init() {
  await loadCurrentUser();
  await loadProviders();
  await Promise.all([loadSettings(), loadTaskList(), loadMonitors(), loadSiteScans()]);
})();
