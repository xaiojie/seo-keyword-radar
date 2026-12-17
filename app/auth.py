from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from fastapi import Request

SESSION_COOKIE_NAME = "seo_radar_session"
SESSION_TTL_REMEMBER = 7 * 24 * 3600   # 7 days
SESSION_TTL_SHORT = 12 * 3600          # 12 hours

# Salted PBKDF2-HMAC-SHA256 hashes (200,000 iterations) — no plaintext passwords in code
PRESET_USER_HASHES: Dict[str, str] = {
    "hedeyong": "pbkdf2_sha256$200000$3231ea76d4495538e5c885e4740ad002$8a20d244719f944f4ab47a6c10409dd52dcf77bdfac0a774787b6174bdf2c2a0",
    "hejie": "pbkdf2_sha256$200000$64f8f904491bb23c1cd61a0ce36b32bb$f9c2adec080611e13e722194856572da3954a6b89689c48ebdb2585c64ac5a6a",
    "luoxiyang": "pbkdf2_sha256$200000$2604c3c1d5ebe08bb87894866db3fc3f$dbad8995d97c22184e6f722b2a03d7dac9b9d975afb03db6390d0310654dba9a",
}

# Lightweight in-memory brute-force protection: max 15 failures per 5 minutes per IP
_LOGIN_FAILS: Dict[str, List[float]] = defaultdict(list)
_FAIL_WINDOW_SEC = 300
_FAIL_LIMIT = 15


def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations).hex()
    return f"pbkdf2_sha256${iterations}${salt}${dk}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_s, salt, expected_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations).hex()
        return hmac.compare_digest(dk, expected_hex)
    except Exception:
        return False


def get_client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if xff:
        return xff
    xri = (request.headers.get("x-real-ip") or "").strip()
    if xri:
        return xri
    return request.client.host if request.client else "unknown"


def is_secure_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto:
        return proto == "https"
    return request.url.scheme == "https"


def check_rate_limit(ip: str) -> Tuple[bool, int]:
    now = time.time()
    recent = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < _FAIL_WINDOW_SEC]
    _LOGIN_FAILS[ip] = recent
    if len(recent) >= _FAIL_LIMIT:
        wait = int(_FAIL_WINDOW_SEC - (now - recent[0])) + 1
        return False, max(1, wait)
    return True, 0


def record_login_failure(ip: str) -> None:
    _LOGIN_FAILS[ip].append(time.time())


def clear_login_failures(ip: str) -> None:
    _LOGIN_FAILS.pop(ip, None)


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def get_request_token(request: Request) -> Optional[str]:
    tok = request.cookies.get(SESSION_COOKIE_NAME)
    if tok and tok.strip():
        return tok.strip()
    return None
