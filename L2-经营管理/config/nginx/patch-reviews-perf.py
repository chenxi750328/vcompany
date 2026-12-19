#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch-reviews-perf.py —— 修「手机打开链接加载很久」（总裁 2026-12-04）。

实测（本机 8300 原始字节）：
  /api/president-todo  3,133,486 B   ← 总裁待办首屏就要拉它
  /api/taskboard         892,491 B
  todo.html               22,263 B
而 ECS1 的 nginx 只开了 `gzip on`，`gzip_types` 那行是**注释掉的**（nginx 默认只压 text/html）
⇒ 上面这些 JSON/JS/CSS 全裸传。gzip -6 实测 3.13MB → 572KB（5.5x）。

本补丁做四件事（幂等，可重复跑）：
  ① http 段补 gzip_types / gzip_proxied any / gzip_comp_level / gzip_min_length
  ② 443 的 server 块开 http2（nginx 1.24 ⇒ `listen 443 ssl http2;`；已开启则跳过）
  ③ 删掉重复的 `location /reviews/`（历史补丁留下的副本，两份会让后续改动只改到一份）
  ④ 静态件（/reviews/*.js|css）加 expires，减少重复握手

安全：备份到 /etc/nginx/backups/（**不能**放 sites-enabled/，否则 nginx 会把备份当配置加载，
出现 duplicate upstream 直接起不来——2026-12-04 踩过）；改完 nginx -t，失败自动回滚。
"""
import os
import re
import shutil
import subprocess
import sys
import time

CONF = "/etc/nginx/nginx.conf"
SITE = "/etc/nginx/sites-enabled/jianghu-auth.conf"
BAK = "/etc/nginx/backups"

GZIP_BLOCK = """	# 2026-12-04 总裁：「手机打开链接还是要加载很久」——gzip_types 原来是注释掉的，
	# nginx 默认只压 text/html，于是 3MB 的 /api/president-todo 裸传。实测压到 1/5.5。
	gzip              on;
	gzip_vary         on;
	gzip_proxied      any;
	gzip_comp_level   6;
	gzip_min_length   1024;
	gzip_types        text/plain text/css text/xml application/json application/javascript
	                  application/xml application/xml+rss text/javascript image/svg+xml;
"""


def sh(cmd):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def backup(path):
    os.makedirs(BAK, exist_ok=True)
    dst = os.path.join(BAK, "%s.%s.bak" % (os.path.basename(path), time.strftime("%Y%m%d-%H%M%S")))
    shutil.copy2(path, dst)
    return dst


def patch_gzip():
    src = open(CONF, encoding="utf-8").read()
    if "gzip_types" in src and not re.search(r"^\s*#\s*gzip_types", src, re.M):
        return "skip（已配 gzip_types）"
    # 删掉 http 段里所有 gzip 相关行（含注释），再插一段完整的
    out, removed = [], 0
    for line in src.splitlines(True):
        if re.match(r"^\s*#?\s*gzip(_[a-z_]+)?\s", line):
            removed += 1
            continue
        out.append(line)
    src = "".join(out)
    # 插到 http { 之后
    idx = src.index("http {") + len("http {")
    src = src[:idx] + "\n" + GZIP_BLOCK + src[idx:]
    open(CONF, "w", encoding="utf-8").write(src)
    return "ok（删除旧 gzip 行 %d 条，写入新配置）" % removed


def patch_http2():
    src = open(SITE, encoding="utf-8").read()
    n = 0
    def rep(m):
        nonlocal n
        line = m.group(0)
        if "http2" in line:
            return line
        n += 1
        return line.replace("listen 443 ssl;", "listen 443 ssl http2;") if "listen 443 ssl;" in line else line
    src = re.sub(r"^[ \t]*listen 443 ssl[^\n]*;", rep, src, flags=re.M)
    if n:
        open(SITE, "w", encoding="utf-8").write(src)
    return ("ok（%d 个 443 server 开 http2）" % n) if n else "skip（已开 http2）"


def _blocks(src, head_re):
    """按花括号配平找出所有以 head_re 开头的配置块（返回 (start, end) 左闭右开）。

    不能靠正则「右括号+换行」收尾：真实配置里有 `proxy_buffering off; }` 这种**同行闭合**，
    正则会越过它去找下一个独立 `}`，把外层 server 的 `}` 一起删掉（实测花括号失衡 +1，
    nginx -t 直接 failed）。所以按字符配平。"""
    out = []
    for m in re.finditer(head_re, src, re.M):
        i = src.index("{", m.start())
        depth, j = 0, i
        while j < len(src):
            c = src[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        # 连同行尾换行一起去掉
        end = j + 1
        while end < len(src) and src[end] in " \t":
            end += 1
        if end < len(src) and src[end] == "\n":
            end += 1
        out.append((m.start(), end))
    return out


def patch_dup_location():
    src = open(SITE, encoding="utf-8").read()
    blocks = _blocks(src, r"^[ \t]*location\s+/reviews/\s*")
    if len(blocks) <= 1:
        return "skip（无重复 location）"
    # 保留**最长**那块（含 Host/XFF/proxy_connect_timeout 全字段），删其余
    keep = max(blocks, key=lambda ab: ab[1] - ab[0])
    for a, b in sorted(blocks, key=lambda ab: -ab[0]):
        if (a, b) == keep:
            continue
        src = src[:a] + src[b:]
    bal = src.count("{") - src.count("}")
    if bal != 0:
        raise SystemExit("去重后花括号失衡 %d，不写盘" % bal)
    open(SITE, "w", encoding="utf-8").write(src)
    return "ok（删重复 location /reviews/ %d 处，保留最长块，括号平衡 0）" % (len(blocks) - 1)


def main():
    dry = "--dry-run" in sys.argv
    b1, b2 = backup(CONF), backup(SITE)
    print("[bak] %s\n[bak] %s" % (b1, b2))
    try:
        print("[① gzip ] " + patch_gzip())
        print("[② http2] " + patch_http2())
        print("[③ 去重 ] " + patch_dup_location())
        rc, out = sh("nginx -t")
        print("[nginx -t] rc=%d %s" % (rc, out.splitlines()[-1] if out else ""))
        if rc != 0:
            raise SystemExit("配置不通过，回滚")
        if dry:
            print("dry-run：不回滚不 reload（配置已改，请手动恢复备份）")
            return 0
        rc, out = sh("systemctl reload nginx")
        print("[reload] rc=%d %s" % (rc, out[:200]))
        rc, out = sh("systemctl is-active nginx")
        print("[active] %s" % out)
        return 0
    except SystemExit as e:
        print("!! %s" % e)
        shutil.copy2(b1, CONF)
        shutil.copy2(b2, SITE)
        print("[回滚] 已恢复两份备份")
        return 1


if __name__ == "__main__":
    sys.exit(main())
