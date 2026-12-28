#!/usr/bin/env python3
"""ledger-backup-check.py — Z-B6 台账每日备份机检（四区方案 V2 §8.2 Z-B6 行）

判据（派单 chat-20261216-131908-6b0367，陈小九-CTO）：
  台账仓群晖每日备份最近一次成功且不超过 26 小时、保留 14 份 ⇒ rc=0。

参考真源：TSK-DEL-0978 tools/backup-ledger-daily.sh（每日 04:00 定时器，
  SRC=/home/cx/dptest；日志 reports/backup-ledger-daily.log；
  NAS 192.168.3.5:5000 FileStation，目录 /home/backup/vcompany-ledger，
  归档名 ledger-YYYYMMDD-HHMMSS.tar.zst，保留策略=最近 14 份）。
本工具对备份链路**只读**（读日志 + FileStation List），不改 SRC、不上传、不删除。

三检查：
  R1 新鲜度：日志中最近一条 result=OK 距今 ≤ max_age_hours（默认 26）。
     无 OK 行 / 日志缺失 / 时间不可解析 ⇒ 判红（fail-closed）。
  R2 保留份数：NAS 归档计数 count：
       count == 0 ⇒ 红（NAS 无任何备份归档）
       count > retention（默认 14）⇒ 红（保留策略未执行，旧档未删）
       0 < count <= retention ⇒ 绿。
     口径说明：「保留 14 份」按「保留策略在执行（上限 14）」判定；
     备份启动未满 14 天时 count < 14 是正常态，等值判据此时不可达。
  R3 rc 码：全绿 ⇒ 0；任一红 ⇒ 1（合法发现）；工具/用法错误 ⇒ 2。

用法：
  tools/ledger-backup-check.py [--log PATH] [--max-age-hours 26] [--retention 14]
                               [--no-nas] [--json]
  --log      备份日志路径（默认 <repo>/reports/backup-ledger-daily.log）
  --no-nas   跳过 R2（仅自证夹具用；生产运行禁止，跳过即不可核验）
  --json     输出机器可读结果
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

NAS_HOST = os.environ.get("LEDGER_BKP_HOST", "192.168.3.5")
NAS_PORT = int(os.environ.get("LEDGER_BKP_PORT", "5000"))
NAS_ACCT = os.environ.get("LEDGER_BKP_ACCT", "vcompany-bkp")
NAS_FSDIR = os.environ.get("LEDGER_BKP_FSDIR", "/home/backup/vcompany-ledger")
CRED_FILE = os.environ.get("LEDGER_BKP_CRED", "/home/cx/.config/vcompany/synology-credentials")
ARCHIVE_PAT = re.compile(r"^ledger-\d{8}-\d{6}\.tar\.zst$")
LOG_LINE_TS = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{4})")
NET_TIMEOUT = 30


def repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_log_path():
    return os.path.join(repo_root(), "reports", "backup-ledger-daily.log")


def parse_last_ok(lines):
    """返回 (最近 result=OK 的 datetime, 原始行)；无 OK 行返回 (None, None)。"""
    best_dt, best_line = None, None
    for line in lines:
        if "result=OK" not in line:
            continue
        m = LOG_LINE_TS.match(line)
        if not m:
            continue
        try:
            dt = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            continue
        if best_dt is None or dt > best_dt:
            best_dt, best_line = dt, line
    return best_dt, best_line


def freshness_verdict(last_ok_dt, now_dt, max_age_hours):
    """纯函数：R1 判定。返回 (green: bool, reason: str)。"""
    if last_ok_dt is None:
        return False, "日志中无 result=OK 记录（备份从未成功或日志损坏）"
    age_h = (now_dt - last_ok_dt).total_seconds() / 3600.0
    if age_h > max_age_hours:
        return False, (f"最近成功备份距今 {age_h:.1f} 小时 > 上限 {max_age_hours} 小时"
                       f"（最近 OK：{last_ok_dt.isoformat()}）")
    return True, f"最近成功备份距今 {age_h:.1f} 小时 ≤ {max_age_hours} 小时"


def retention_verdict(count, retention):
    """纯函数：R2 判定。返回 (green: bool, reason: str)。"""
    if count == 0:
        return False, "NAS 上无任何 ledger-*.tar.zst 归档（无备份产物）"
    if count > retention:
        return False, (f"NAS 归档 {count} 份 > 保留上限 {retention} 份（保留策略未执行）")
    return True, f"NAS 归档 {count} 份 ≤ 保留上限 {retention} 份（保留策略在执行）"


def _http_get_json(url, timeout=NET_TIMEOUT):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def _login():
    data = urllib.parse.urlencode({
        "api": "SYNO.API.Auth", "version": "6", "method": "login",
        "account": NAS_ACCT,
        "passwd": _bkp_password(),
        "session": "FileStation", "format": "cookie",
    }).encode()
    url = f"http://{NAS_HOST}:{NAS_PORT}/webapi/auth.cgi"
    d = json.load(urllib.request.urlopen(urllib.request.Request(url, data=data),
                                         timeout=NET_TIMEOUT))
    return d.get("data", {}).get("sid")


def _bkp_password():
    with open(CRED_FILE, encoding="utf-8") as f:
        for line in f:
            k, _, v = line.partition("=")
            if k.strip() == "bkp_password":
                return v.strip()
    raise RuntimeError("creds 文件缺 bkp_password")


def _logout(sid):
    q = urllib.parse.urlencode({"api": "SYNO.API.Auth", "version": "1",
                                "method": "logout", "_sid": sid})
    try:
        urllib.request.urlopen(f"http://{NAS_HOST}:{NAS_PORT}/webapi/auth.cgi?{q}",
                               timeout=10)
    except Exception:
        pass


def nas_archive_count():
    """列出 NAS 备份目录，返回 (count, 错误信息)。成功时错误为 None。"""
    sid = _login()
    if not sid:
        return None, "NAS login 失败（未取到 sid）"
    try:
        files, offset = [], 0
        while True:
            q = urllib.parse.urlencode({
                "api": "SYNO.FileStation.List", "version": "2", "method": "list",
                "folder_path": NAS_FSDIR, "offset": offset, "_sid": sid})
            d = _http_get_json(f"http://{NAS_HOST}:{NAS_PORT}/webapi/entry.cgi?{q}")
            fs = d.get("data", {}).get("files", [])
            files += fs
            total = d.get("data", {}).get("total", 0)
            if offset + len(fs) >= total or not fs:
                break
            offset += len(fs)
        archives = [f["name"] for f in files if ARCHIVE_PAT.match(f.get("name", ""))]
        return len(archives), None
    finally:
        _logout(sid)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Z-B6 台账每日备份机检（只读）")
    ap.add_argument("--log", default=default_log_path())
    ap.add_argument("--max-age-hours", type=float, default=26.0)
    ap.add_argument("--retention", type=int, default=14)
    ap.add_argument("--no-nas", action="store_true",
                    help="跳过 R2 保留份数检查（仅自证夹具用）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    results = []
    reds = 0

    # R1 新鲜度
    try:
        with open(args.log, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError as e:
        results.append(("R1-新鲜度", False, f"备份日志不可读：{args.log}（{e}）"))
        reds += 1
        last_ok_dt = None
    else:
        last_ok_dt, ok_line = parse_last_ok(lines)
        now_dt = datetime.now().astimezone()
        green, reason = freshness_verdict(last_ok_dt, now_dt, args.max_age_hours)
        results.append(("R1-新鲜度", green, reason))
        if not green:
            reds += 1

    # R2 保留份数（NAS 只读 List）
    nas_count = None
    if args.no_nas:
        results.append(("R2-保留份数", True,
                        "已跳过（--no-nas，仅自证模式；生产不可核验保留份数）"))
    else:
        try:
            nas_count, err = nas_archive_count()
        except Exception as e:
            nas_count, err = None, f"NAS 不可核验：{type(e).__name__}: {e}"
        if err is not None or nas_count is None:
            # fail-closed：不可核验 ⇒ 判红
            results.append(("R2-保留份数", False, err or "NAS 返回异常"))
            reds += 1
        else:
            green, reason = retention_verdict(nas_count, args.retention)
            results.append(("R2-保留份数", green, reason))
            if not green:
                reds += 1

    rc = 1 if reds else 0
    if args.json:
        print(json.dumps({
            "rc": rc,
            "log": args.log,
            "last_ok": last_ok_dt.isoformat() if last_ok_dt else None,
            "nas_archive_count": nas_count,
            "checks": [{"name": n, "green": g, "reason": r} for n, g, r in results],
        }, ensure_ascii=False, indent=2))
    else:
        for name, green, reason in results:
            print(f"[{'绿' if green else '红'}] {name}：{reason}")
        print(f"汇总：红 {reds} 项 ⇒ {'PASS' if rc == 0 else 'FAIL'}（rc={rc}）")
    return rc


if __name__ == "__main__":
    sys.exit(main())