#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""linktoken.py —— 评审台免密入场券（HMAC 签名，无状态）。

背景（总裁 2026-12-04）：「手机发的链接要能直接点进去，不要进去又输入账号密码，烦不烦。」
做法：飞书推送里的链接走 /go?t=<ticket>&to=<目标路径>，
      服务端验签 → Set-Cookie reviews_auth（30 天）→ 302 到目标页；之后 30 天不再问。

签名：HMAC-SHA256(secret, "reviews:<exp>")[:32]，secret 在 ~/.config/cog/reviews-link.key（0600）。
判据：过期即失效；改一个字符即失效（见 tools/_test-reviews-link.py）。
"""
from __future__ import annotations

import hashlib
import hmac
import os
import pathlib
import secrets
import time

KEY_PATH = pathlib.Path(os.environ.get("REVIEWS_LINK_KEY", "/home/cx/.config/cog/reviews-link.key"))
COOKIE = "reviews_auth"
TTL_DAYS = 30


def key() -> bytes:
    """读签名密钥；不存在则生成（0600）。"""
    try:
        k = KEY_PATH.read_bytes().strip()
        if len(k) >= 32:
            return k
    except FileNotFoundError:
        pass
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    k = secrets.token_hex(32).encode()
    KEY_PATH.write_bytes(k + b"\n")
    os.chmod(KEY_PATH, 0o600)
    return k


def _sign(exp: int) -> str:
    return hmac.new(key(), ("reviews:%d" % exp).encode(), hashlib.sha256).hexdigest()[:32]


def make(ttl_days: int = TTL_DAYS, now: float | None = None) -> str:
    exp = int((now if now is not None else time.time()) + ttl_days * 86400)
    return "%d.%s" % (exp, _sign(exp))


def verify(tok: str, now: float | None = None) -> bool:
    """验签 + 验期。任何异常一律 False（不抛）。"""
    try:
        exp_s, sig = str(tok).split(".", 1)
        exp = int(exp_s)
    except Exception:
        return False
    if exp < (now if now is not None else time.time()):
        return False
    try:
        return hmac.compare_digest(sig, _sign(exp))
    except Exception:
        return False


def link(base: str, page: str, anchor: str = "", ttl_days: int = TTL_DAYS) -> str:
    """生成免密链接：base 形如 https://host/reviews，page 形如 req.html，anchor 形如 REQ-003。

    ★ to 必须给**路径**（/reviews/todo.html#X），不能给整条 URL：
      服务端只接受以 / 开头的站内路径（防开放重定向），给绝对 URL 会被打回首页。
      2026-12-04 实踩：第一版给的是绝对 URL ⇒ 手机点开落在 jianghu 首页而不是评审台。
    """
    from urllib.parse import quote, urlparse
    path = (urlparse(base).path or "").rstrip("/")
    target = "%s/%s" % (path, page.lstrip("/")) if path else "/" + page.lstrip("/")
    if anchor:
        target += "#" + anchor
    return "%s/go?t=%s&to=%s" % (base.rstrip("/"), make(ttl_days), quote(target, safe=""))
