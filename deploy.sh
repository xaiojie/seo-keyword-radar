#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# SEO Keyword Radar — Linux 一键部署脚本
# 支持：
#   - 部署模式：Docker Compose（推荐）或 Python venv + systemd
#   - 自定义服务端口与绑定域名
#   - Nginx 反向代理（可选，内置 SSE 流式进度防缓冲配置）
#   - HTTPS 证书签名（可选：跳过 / Let's Encrypt 自动签发 / OpenSSL 自签名）
# ==============================================================================

APP_NAME="seo-keyword-radar"
APP_DIR="$(cd "$(dirname "$0")" && pwd)"

# Default values
DEPLOY_MODE=""         # docker | python
APP_PORT="8765"
ENABLE_NGINX=""        # y | n
DOMAIN=""
NGINX_PORT="80"
HTTPS_MODE=""          # none | letsencrypt | selfsigned
SSL_EMAIL=""
NON_INTERACTIVE=false
ACTION="install"       # install | uninstall

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m'

log_info()  { echo -e "${BLUE}[INFO]${NC} $*"; }
log_ok()    { echo -e "${GREEN}[ OK ]${NC} $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
log_err()   { echo -e "${RED}[ERR ]${NC} $*" >&2; }

usage() {
  cat <<EOF
用法: ./deploy.sh [选项]

不带参数运行将进入交互式向导；也可直接通过参数静默部署：

选项:
  --mode <docker|python>              部署模式（默认交互选择，推荐 docker）
  --port <端口号>                     后端服务端口（默认 8765）
  --nginx <y|n>                       是否配置 Nginx 反向代理（默认可选）
  --domain <域名>                     绑定域名（开启 Nginx 时可填，例如 seo.example.com）
  --nginx-port <端口号>               Nginx HTTP 监听端口（默认 80）
  --https <none|letsencrypt|selfsigned> HTTPS 证书模式（开启 Nginx 时可选，默认 none）
  --email <邮箱>                      Let's Encrypt 签发证书通知邮箱
  --non-interactive                   非交互模式（未传参数使用默认值）
  --uninstall                         停止服务并清理 Nginx/systemd 配置（保留 data/ 数据库）
  -h, --help                          显示本帮助信息

示例:
  1) 交互式部署（推荐）:
     sudo ./deploy.sh

  2) 仅 Docker 启动，不配 Nginx / HTTPS，监听 9000 端口:
     sudo ./deploy.sh --mode docker --port 9000 --nginx n --non-interactive

  3) Docker + Nginx 反代 + Let's Encrypt 自动 HTTPS:
     sudo ./deploy.sh --mode docker --port 8765 --nginx y --domain seo.example.com --https letsencrypt --email ops@example.com --non-interactive

  4) Docker + Nginx 反代（纯 HTTP，不签 HTTPS）:
     sudo ./deploy.sh --mode docker --port 8765 --nginx y --domain seo.example.com --https none --non-interactive
EOF
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --mode)            DEPLOY_MODE="${2:-}"; shift 2 ;;
      --port)            APP_PORT="${2:-}"; shift 2 ;;
      --nginx)           ENABLE_NGINX="${2:-}"; shift 2 ;;
      --domain)          DOMAIN="${2:-}"; shift 2 ;;
      --nginx-port)      NGINX_PORT="${2:-}"; shift 2 ;;
      --https)           HTTPS_MODE="${2:-}"; shift 2 ;;
      --email)           SSL_EMAIL="${2:-}"; shift 2 ;;
      --non-interactive) NON_INTERACTIVE=true; shift ;;
      --uninstall)       ACTION="uninstall"; shift ;;
      -h|--help)         usage; exit 0 ;;
      *)                 log_err "未知参数: $1"; usage; exit 1 ;;
    esac
  done
}

detect_pkg_mgr() {
  if command -v apt-get >/dev/null 2>&1; then
    echo "apt"
  elif command -v dnf >/dev/null 2>&1; then
    echo "dnf"
  elif command -v yum >/dev/null 2>&1; then
    echo "yum"
  else
    echo "unknown"
  fi
}

require_root_if_needed() {
  if [[ "$EUID" -ne 0 ]]; then
    if command -v sudo >/dev/null 2>&1; then
      SUDO="sudo"
    else
      log_err "当前操作需要 root 权限（请使用 root 或 sudo 运行）"
      exit 1
    fi
  else
    SUDO=""
  fi
}

install_pkg() {
  local pkg="$1"
  local mgr
  mgr="$(detect_pkg_mgr)"
  require_root_if_needed
  case "$mgr" in
    apt)
      $SUDO apt-get update -qq
      $SUDO DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$pkg"
      ;;
    dnf)
      $SUDO dnf install -y -q "$pkg"
      ;;
    yum)
      $SUDO yum install -y -q "$pkg"
      ;;
    *)
      log_err "无法识别系统包管理器，请手动安装: $pkg"
      exit 1
      ;;
  esac
}

validate_port() {
  local p="$1"
  if ! [[ "$p" =~ ^[0-9]+$ ]] || (( p < 1 || p > 65535 )); then
    log_err "无效端口号: $p（需为 1-65535 整数）"
    exit 1
  fi
}

prompt_config() {
  echo "============================================================"
  echo "  SEO Keyword Radar 一键部署向导"
  echo "  项目目录: ${APP_DIR}"
  echo "============================================================"

  # 1. Deploy mode
  if [[ -z "$DEPLOY_MODE" ]]; then
    if [[ "$NON_INTERACTIVE" == true ]]; then
      DEPLOY_MODE="docker"
    else
      local default_mode="docker"
      if ! command -v docker >/dev/null 2>&1; then
        default_mode="python"
      fi
      read -rp "1. 选择部署方式 [docker/python] (默认 ${default_mode}): " ans
      DEPLOY_MODE="${ans:-$default_mode}"
    fi
  fi
  DEPLOY_MODE="$(echo "$DEPLOY_MODE" | tr '[:upper:]' '[:lower:]')"
  if [[ "$DEPLOY_MODE" != "docker" && "$DEPLOY_MODE" != "python" ]]; then
    log_err "不支持的部署模式: $DEPLOY_MODE（仅支持 docker 或 python）"
    exit 1
  fi

  # 2. App Port
  if [[ "$NON_INTERACTIVE" != true ]]; then
    read -rp "2. 后端服务监听端口 (默认 ${APP_PORT}): " ans
    APP_PORT="${ans:-$APP_PORT}"
  fi
  validate_port "$APP_PORT"

  # 3. Optional Nginx Reverse Proxy
  if [[ -z "$ENABLE_NGINX" ]]; then
    if [[ "$NON_INTERACTIVE" == true ]]; then
      ENABLE_NGINX="n"
    else
      read -rp "3. 是否配置 Nginx 反向代理? [y/N] (默认 n): " ans
      ENABLE_NGINX="${ans:-n}"
    fi
  fi
  ENABLE_NGINX="$(echo "$ENABLE_NGINX" | tr '[:upper:]' '[:lower:]')"

  if [[ "$ENABLE_NGINX" == "y" || "$ENABLE_NGINX" == "yes" ]]; then
    ENABLE_NGINX="y"
    if [[ -z "$DOMAIN" && "$NON_INTERACTIVE" != true ]]; then
      read -rp "   请输入绑定域名（如 seo.example.com，留空则匹配服务器IP）: " ans
      DOMAIN="${ans:-}"
    fi
    if [[ "$NON_INTERACTIVE" != true ]]; then
      read -rp "   Nginx HTTP 对外监听端口 (默认 ${NGINX_PORT}): " ans
      NGINX_PORT="${ans:-$NGINX_PORT}"
    fi
    validate_port "$NGINX_PORT"

    # 4. Optional HTTPS signing
    if [[ -z "$HTTPS_MODE" ]]; then
      if [[ "$NON_INTERACTIVE" == true ]]; then
        HTTPS_MODE="none"
      else
        echo "4. 是否配置 HTTPS 证书签名（可选）?"
        echo "   [1] 不配置 HTTPS（纯 HTTP 访问，默认）"
        echo "   [2] Let's Encrypt 免费正式证书（Certbot 自动签发与续期，需域名已解析到本机且开放 80/443）"
        echo "   [3] OpenSSL 自签名证书（适合内网/测试域名）"
        read -rp "   请选择 [1/2/3] (默认 1): " ans
        case "${ans:-1}" in
          2) HTTPS_MODE="letsencrypt" ;;
          3) HTTPS_MODE="selfsigned" ;;
          *) HTTPS_MODE="none" ;;
        esac
      fi
    fi

    HTTPS_MODE="$(echo "$HTTPS_MODE" | tr '[:upper:]' '[:lower:]')"
    if [[ "$HTTPS_MODE" == "letsencrypt" ]]; then
      if [[ -z "$DOMAIN" ]]; then
        log_err "Let's Encrypt 必须填写已解析到本机的公网域名！"
        exit 1
      fi
      if [[ -z "$SSL_EMAIL" && "$NON_INTERACTIVE" != true ]]; then
        read -rp "   请输入证书到期提醒邮箱 (如 ops@${DOMAIN}): " ans
        SSL_EMAIL="${ans:-ops@${DOMAIN}}"
      fi
      SSL_EMAIL="${SSL_EMAIL:-ops@${DOMAIN}}"
    fi
  else
    ENABLE_NGINX="n"
    HTTPS_MODE="none"
  fi

  echo ""
  log_info "部署配置确认："
  echo "  - 部署模式  : ${DEPLOY_MODE}"
  echo "  - 后端端口  : ${APP_PORT}"
  echo "  - Nginx反代 : ${ENABLE_NGINX} $( [[ "$ENABLE_NGINX" == "y" ]] && echo "(域名: ${DOMAIN:-_}, 端口: ${NGINX_PORT})" )"
  echo "  - HTTPS签名 : ${HTTPS_MODE}"
  echo ""
}

deploy_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    log_err "未检测到 docker，请先安装 Docker 或使用 --mode python 裸机部署"
    exit 1
  fi

  local compose_cmd=""
  if docker compose version >/dev/null 2>&1; then
    compose_cmd="docker compose"
  elif command -v docker-compose >/dev/null 2>&1; then
    compose_cmd="docker-compose"
  else
    log_err "未检测到 docker compose 插件"
    exit 1
  fi

  mkdir -p "${APP_DIR}/data"

  # Bind to 127.0.0.1 when Nginx proxy is enabled, or 0.0.0.0 for direct port access
  local bind_host="0.0.0.0"
  if [[ "$ENABLE_NGINX" == "y" ]]; then
    bind_host="127.0.0.1"
  fi

  log_info "正在写入 .env 端口配置（${bind_host}:${APP_PORT}->8765）..."
  cat > "${APP_DIR}/.env" <<EOF
APP_BIND_HOST=${bind_host}
APP_PORT=${APP_PORT}
EOF

  log_info "正在构建并启动 Docker 容器..."
  (cd "$APP_DIR" && $compose_cmd up -d --build)
  log_ok "Docker 服务已启动（端口 ${bind_host}:${APP_PORT}）"
}

deploy_python_systemd() {
  if ! command -v python3 >/dev/null 2>&1; then
    log_err "未检测到 python3，请先安装 Python 3.9+"
    exit 1
  fi

  mkdir -p "${APP_DIR}/data"
  log_info "正在准备 Python 虚拟环境并安装依赖..."
  if [[ ! -d "${APP_DIR}/.venv" ]]; then
    python3 -m venv "${APP_DIR}/.venv"
  fi
  "${APP_DIR}/.venv/bin/pip" install --upgrade pip -q
  "${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt" -q

  local bind_host="0.0.0.0"
  if [[ "$ENABLE_NGINX" == "y" ]]; then
    bind_host="127.0.0.1"
  fi

  if command -v systemctl >/dev/null 2>&1 && [[ "$(uname -s)" == "Linux" ]]; then
    require_root_if_needed
    local run_user="${SUDO_USER:-$(whoami)}"
    local svc_file="/etc/systemd/system/${APP_NAME}.service"
    log_info "正在写入 systemd 守护服务: ${svc_file}"
    $SUDO tee "$svc_file" >/dev/null <<EOF
[Unit]
Description=SEO Keyword Radar Web Service
After=network.target

[Service]
Type=simple
User=${run_user}
WorkingDirectory=${APP_DIR}
Environment="PYTHONUNBUFFERED=1"
ExecStart=${APP_DIR}/.venv/bin/uvicorn app.main:app --host ${bind_host} --port ${APP_PORT}
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
    $SUDO systemctl daemon-reload
    $SUDO systemctl enable --now "${APP_NAME}"
    $SUDO systemctl restart "${APP_NAME}"
    log_ok "systemd 服务 ${APP_NAME} 已启动（${bind_host}:${APP_PORT}）"
  else
    log_warn "当前非 Linux systemd 环境（例如 macOS），改为后台 nohup 启动..."
    pkill -f "uvicorn app.main:app.*--port ${APP_PORT}" 2>/dev/null || true
    nohup "${APP_DIR}/.venv/bin/uvicorn" app.main:app --host "${bind_host}" --port "${APP_PORT}" > "${APP_DIR}/data/server.log" 2>&1 &
    log_ok "已后台启动（日志: ${APP_DIR}/data/server.log）"
  fi
}

setup_nginx_and_https() {
  require_root_if_needed

  if ! command -v nginx >/dev/null 2>&1; then
    log_info "未检测到 Nginx，正在自动安装..."
    install_pkg nginx
  fi

  local conf_path=""
  local enabled_link=""
  if [[ -d "/etc/nginx/sites-available" && -d "/etc/nginx/sites-enabled" ]]; then
    conf_path="/etc/nginx/sites-available/${APP_NAME}.conf"
    enabled_link="/etc/nginx/sites-enabled/${APP_NAME}.conf"
  else
    conf_path="/etc/nginx/conf.d/${APP_NAME}.conf"
  fi

  local server_name="${DOMAIN:-_}"

  # Base HTTP Reverse Proxy config (with SSE streaming support!)
  if [[ "$HTTPS_MODE" == "selfsigned" ]]; then
    if ! command -v openssl >/dev/null 2>&1; then
      install_pkg openssl
    fi
    local ssl_dir="/etc/nginx/ssl/${APP_NAME}"
    $SUDO mkdir -p "$ssl_dir"
    local cn="${DOMAIN:-localhost}"
    log_info "正在生成 10 年有效期自签名 SSL 证书（CN=${cn}）..."
    $SUDO openssl req -x509 -nodes -days 3650 -newkey rsa:2048 \
      -keyout "${ssl_dir}/privkey.pem" \
      -out "${ssl_dir}/fullchain.pem" \
      -subj "/C=CN/ST=Beijing/L=Beijing/O=SEORadar/CN=${cn}" >/dev/null 2>&1

    $SUDO tee "$conf_path" >/dev/null <<EOF
server {
    listen ${NGINX_PORT};
    server_name ${server_name};
    return 301 https://\$host\$request_uri;
}

server {
    listen 443 ssl http2;
    server_name ${server_name};

    ssl_certificate     ${ssl_dir}/fullchain.pem;
    ssl_certificate_key ${ssl_dir}/privkey.pem;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;

    client_max_body_size 20M;

    # SSE 实时进度流专用配置（禁用代理缓冲）
    location ~ ^/api/tasks/[0-9]+/stream$ {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_buffering off;
        proxy_cache off;
        chunked_transfer_encoding off;
        proxy_read_timeout 3600s;
    }

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 180s;
    }
}
EOF
  else
    # Pure HTTP or Let's Encrypt pre-config (Certbot will upgrade this block to 443 automatically)
    $SUDO tee "$conf_path" >/dev/null <<EOF
server {
    listen ${NGINX_PORT};
    server_name ${server_name};

    client_max_body_size 20M;

    # SSE 实时进度流专用配置（禁用代理缓冲）
    location ~ ^/api/tasks/[0-9]+/stream$ {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_buffering off;
        proxy_cache off;
        chunked_transfer_encoding off;
        proxy_read_timeout 3600s;
    }

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 180s;
    }
}
EOF
  fi

  if [[ -n "$enabled_link" ]]; then
    $SUDO ln -sf "$conf_path" "$enabled_link"
  fi

  log_info "校验并重载 Nginx 配置..."
  $SUDO nginx -t
  $SUDO systemctl enable nginx >/dev/null 2>&1 || true
  $SUDO systemctl reload nginx || $SUDO systemctl restart nginx
  log_ok "Nginx 反向代理已生效: ${conf_path}"

  if [[ "$HTTPS_MODE" == "letsencrypt" ]]; then
    if ! command -v certbot >/dev/null 2>&1; then
      log_info "正在安装 Certbot 与 Nginx 插件..."
      install_pkg certbot
      install_pkg python3-certbot-nginx || true
    fi
    log_info "正在通过 Let's Encrypt 为 ${DOMAIN} 签发正式 HTTPS 证书..."
    $SUDO certbot --nginx -d "${DOMAIN}" --non-interactive --agree-tos -m "${SSL_EMAIL}" --redirect
    log_ok "HTTPS 正式证书签发成功（Certbot 将自动续期）"
  fi
}

health_check() {
  log_info "等待服务健康检查 (http://127.0.0.1:${APP_PORT}/api/health)..."
  for _ in $(seq 1 20); do
    if curl -fsS "http://127.0.0.1:${APP_PORT}/api/health" >/dev/null 2>&1; then
      log_ok "后端健康检查通过！"
      return 0
    fi
    sleep 1
  done
  log_warn "健康检查暂未响应，请通过 docker compose logs 或 journalctl -u ${APP_NAME} 查看日志"
}

do_uninstall() {
  log_info "正在停止并清理 ${APP_NAME} 部署（本地 data/ 数据库将被保留）..."
  if [[ -f "${APP_DIR}/docker-compose.yml" ]] && command -v docker >/dev/null 2>&1; then
    (cd "$APP_DIR" && docker compose down 2>/dev/null || true)
    rm -f "${APP_DIR}/docker-compose.override.yml"
  fi
  if command -v systemctl >/dev/null 2>&1 && [[ -f "/etc/systemd/system/${APP_NAME}.service" ]]; then
    require_root_if_needed
    $SUDO systemctl disable --now "${APP_NAME}" 2>/dev/null || true
    $SUDO rm -f "/etc/systemd/system/${APP_NAME}.service"
    $SUDO systemctl daemon-reload
  fi
  for p in "/etc/nginx/sites-enabled/${APP_NAME}.conf" "/etc/nginx/sites-available/${APP_NAME}.conf" "/etc/nginx/conf.d/${APP_NAME}.conf"; do
    if [[ -e "$p" || -L "$p" ]]; then
      require_root_if_needed
      $SUDO rm -f "$p"
    fi
  done
  if command -v nginx >/dev/null 2>&1; then
    require_root_if_needed
    $SUDO nginx -t >/dev/null 2>&1 && $SUDO systemctl reload nginx 2>/dev/null || true
  fi
  log_ok "卸载清理完成（数据目录 ${APP_DIR}/data 已安全保留）"
}

print_summary() {
  echo ""
  echo "============================================================"
  echo -e "${GREEN}  部署完成！SEO Keyword Radar 已就绪${NC}"
  echo "============================================================"
  if [[ "$ENABLE_NGINX" == "y" ]]; then
    local host_display="${DOMAIN:-<服务器公网IP>}"
    if [[ "$HTTPS_MODE" != "none" ]]; then
      echo "  访问地址 : https://${host_display}"
      [[ "$HTTPS_MODE" == "selfsigned" ]] && echo "  提示     : 当前为自签名证书，浏览器首次访问点击“继续前往”即可"
    else
      if [[ "$NGINX_PORT" == "80" ]]; then
        echo "  访问地址 : http://${host_display}"
      else
        echo "  访问地址 : http://${host_display}:${NGINX_PORT}"
      fi
    fi
  else
    echo "  访问地址 : http://<服务器IP>:${APP_PORT}"
    echo "  提示     : 请确保防火墙/安全组已放行 TCP ${APP_PORT} 端口"
  fi
  echo "  数据目录 : ${APP_DIR}/data/seo_radar.db"
  echo "  卸载命令 : ./deploy.sh --uninstall"
  echo "============================================================"
}

main() {
  parse_args "$@"
  if [[ "$ACTION" == "uninstall" ]]; then
    do_uninstall
    exit 0
  fi

  prompt_config
  if [[ "$DEPLOY_MODE" == "docker" ]]; then
    deploy_docker
  else
    deploy_python_systemd
  fi

  if [[ "$ENABLE_NGINX" == "y" ]]; then
    setup_nginx_and_https
  fi

  health_check
  print_summary
}

main "$@"
