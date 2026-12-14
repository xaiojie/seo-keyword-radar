# SEO Keyword Radar

**自动化全网 SEO 关键词爬取、竞品 TDK 审计、大模型改写建议与定时复测监控 Web 系统**

只需输入**自有目标页面 URL**（未上线新页可留空）与 **1~5 个核心关键词**，系统即可自动完成多搜索引擎下拉词裂变采集、SERP 头部竞品自动发现、落地页 TDK/Schema 体检、覆盖缺口分级、AI 深度改写建议（含 `FAQPage` JSON-LD）、定时复测趋势追踪以及一键导出多 Sheet 专业 Excel 报告。

---

## 核心特性

### 1. 智能扩词与 9 路多引擎并发采集
- **动态词根裂变**：输入核心大词后自动拼接高频搜索意图修饰词（软件 / 工具 / 在线 / 免费 / AI / 网站 / APP / 教程 / API / 批量等），支持 `快速`、`标准`、`深度（含二级递归扩词）` 三档采集深度。
- **多引擎全网覆盖**：并发拉取 **百度、360、Bing（中/英）、Google（中/英）、B站、YouTube（中/英）** 真实搜索下拉词，自动按内外网智能分流（国内引擎直连提速、海外引擎走代理）。
- **相关性精筛与热度模型**：自动过滤无关泛词与低质噪声，结合覆盖引擎数、跨词根命中频次和最高下拉排名计算综合热度分。

### 2. SERP 双引擎自动发现竞品 & 页面 SEO 技术审计
- **多 SERP 引擎独立配置与智能双引擎模式**：
  - 支持同时保存 **博查 AI Search（国内直连）** 与 **Serper.dev（Google 全球）** 密钥，开启「智能双引擎」后自动合并去重国内外头部竞品；
  - 亦支持 **SerpApi（Google / 百度）** 与 **Tavily Search**；
  - 自动过滤百科、论坛、纯资讯门户，聚焦真实工具/产品竞品落地页。
- **全维度 HTML 审计**：自动抓取自有页与竞品页的 `Title`、`Meta Keywords`、`Meta Description`、`H1/H2/H3`、`Canonical`、`Hreflang`、`JSON-LD Schema` 与正文字符数，给出 0~100 技术 SEO 得分；内置国内直连 / 海外代理双路回退。
- **新页面规划模式**：自有 URL 留空即可进入纯词库 + 竞品调研模式，直接为待建新专题页输出从零建站 TDK 方案。

### 3. 搜索意图聚类、覆盖率对比与 AI 深度顾问
- **8 大搜索意图自动归类**：工具选型/商业转化、免费/在线诉求、问答/教程意图、特定语种/双语、垂直场景/出海B端、核心技术/细分功能、核心泛词、含平台/竞品/生态词。
- **5 级覆盖度判定 & P0/P1/P2 分级**：精准区分 `TDK/标题精确覆盖`、`TDK拆分覆盖`、`仅正文提及` 与 `完全缺失(Gap)`。
- **预设 11 家大模型供应商 + 自动拉取模型**：
  - 内置 **DeepSeek、OpenAI、Google Gemini、通义千问（百炼）、智谱 GLM、Moonshot / Kimi、硅基流动、豆包（火山方舟）、OpenRouter、本地 Ollama** 及自定义 OpenAI 兼容接口；
  - 粘贴 API Key 后自动拉取可用模型列表，原生启用 JSON Mode，自动输出 **TDK/H1 改写对照、一键复制的 `FAQPage` JSON-LD 代码、Quick Wins 清单及内容截流排期**（未配 Key 时自动启用内置规则引擎兜底）。

### 4. 定时复测监控 & 一键导出多 Sheet Excel
- **APScheduler 周期复测**：支持按 24 小时 / 3 天 / 7 天 / 14 天自动重跑，绘制 Top 50 覆盖率变化趋势图，支持任意两期复测的 **新增覆盖词 / 退步词 / 新出现 P0 缺口** Diff 对比。
- **专业 Excel 报告导出**：一键导出带样式、自动筛选、冻结表头与动态 Excel 公式的 4 Sheet 工作簿（`总览与优化建议`、`P0核心缺口`、`全量词库`、`竞品SEO对比审计`）。

---

## 技术栈与架构

- **后端**：Python 3.9+ / FastAPI / Uvicorn / `httpx[socks]` / APScheduler / OpenPyXL / SQLite (WAL)
- **前端**：原生 HTML5 + CSS3 + ES6（零构建、零外部 CDN 依赖，内建 SSE 实时进度与 SVG 趋势图）
- **部署**：本地一键脚本或单容器 Docker Compose，零外部中间件依赖

```text
seo-keyword-radar/
├── app/
│   ├── main.py             # FastAPI 接口路由、SSE 推送与静态资源托管
│   ├── db.py               # SQLite 持久化层（任务/词库/审计/监控/配置）
│   ├── crawler.py          # 动态扩词、9路引擎下拉采集、双路页面审计与缺口计算
│   ├── serp.py             # SERP 自动发现竞品（博查+Serper双引擎 / SerpApi / Tavily）
│   ├── llm_advisor.py      # 11家大模型预设、模型自动拉取与 JSON Mode 优化顾问
│   ├── runner.py           # 异步任务编排、SSE 事件广播与 APScheduler 定时调度
│   ├── excel_exporter.py   # 多 Sheet 带动态公式 Excel 生成器
│   └── static/             # Web 前端界面（index.html / styles.css / app.js）
├── data/                   # 运行时本地 SQLite 数据库（已加入 .gitignore）
├── requirements.txt
├── start.sh                # macOS / Linux 本地一键启动脚本
├── Dockerfile
└── docker-compose.yml
```

---

## 快速开始

### 方式一：本地一键启动（macOS / Linux）

```bash
git clone https://github.com/xaiojie/seo-keyword-radar.git
cd seo-keyword-radar
chmod +x start.sh
./start.sh
```

脚本会自动创建 `.venv`、安装依赖并在 **http://127.0.0.1:8765** 启动服务（可通过 `PORT=9000 ./start.sh` 指定端口）。

### 方式二：Docker Compose 部署（推荐服务器/团队共用）

```bash
git clone https://github.com/xaiojie/seo-keyword-radar.git
cd seo-keyword-radar
docker compose up -d --build
```

部署完成后访问 `http://<服务器IP>:8765`，所有历史任务与配置持久化在 `./data/seo_radar.db`。

### 方式三：Linux 服务器一键部署脚本（支持自定义端口 / 可选 Nginx 反代与 HTTPS）

```bash
git clone https://github.com/xaiojie/seo-keyword-radar.git
cd seo-keyword-radar
chmod +x deploy.sh

# 交互式向导（依次选择 Docker/Python、端口、是否配 Nginx 域名、是否签 HTTPS）
sudo ./deploy.sh
```

也支持命令行静默一键执行：

```bash
# 仅启动服务（不配置 Nginx 和 HTTPS），指定 9000 端口
sudo ./deploy.sh --mode docker --port 9000 --nginx n --non-interactive

# Docker + Nginx 反代（纯 HTTP，不签 HTTPS）
sudo ./deploy.sh --mode docker --port 8765 --nginx y --domain seo.example.com --https none --non-interactive

# Docker + Nginx 反代 + Let's Encrypt 自动签发正式 HTTPS 证书
sudo ./deploy.sh --mode docker --port 8765 --nginx y --domain seo.example.com --https letsencrypt --email ops@example.com --non-interactive

# 卸载服务与 Nginx 配置（自动保留 ./data 数据库）
sudo ./deploy.sh --uninstall
```

---

## 使用流程

1. **① API 配置（可选）**：进入左侧「API 与系统配置」：
   - **大模型配置**：选择预设供应商（如 DeepSeek / OpenAI / Gemini / 通义千问）并填入 API Key，系统自动拉取模型列表，点击测试后保存；
   - **SERP 配置**：填入博查 AI Search 与 Serper.dev Key，开启「智能双引擎」即可自动发现国内外竞品。
2. **② 新建抓取任务**：输入目标页面 URL（新页规划可留空）与 1~5 个核心大词，点击「开始全网爬取与对比」。
3. **③ 看板分析与导出**：在分析看板按优先级/意图/覆盖状态筛选缺口词，查看竞品 TDK 对比与 AI 改写建议，点击「导出 Excel」下载完整报表。
4. **④ 定时复测追踪**：在看板顶部点击「设为定时监控」，页面改版上线后按周期自动复测并对比覆盖率提升。

---

## 安全说明

- 所有第三方 API Key（SERP / 大模型）均仅保存在本地 `data/seo_radar.db` 中，不会上传至任何第三方服务；
- `.gitignore` 已默认忽略 `data/`、`.venv/` 与 `.env`，提交代码前请确保不要手动追踪数据库文件。
