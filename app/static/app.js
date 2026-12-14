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

// Tabs inside dashboard
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(btn.dataset.tab).classList.add("active");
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

// Init
(async function init() {
  await loadProviders();
  await Promise.all([loadSettings(), loadTaskList(), loadMonitors()]);
})();
