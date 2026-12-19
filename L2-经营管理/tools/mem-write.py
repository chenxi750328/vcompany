#!/usr/bin/env python3
"""COG 记忆写入器 —— flock 串行化 + 原子替换，避免多 DSH 会话并发覆盖。
+ 三层命名空间（TSK-DEL-20261114 记忆命名空间隔离，设计 V1.0 §3.1/§3.2）：
    NS-CLONE  data/<ag>/memory/clones/<clone>.md   仅该分身可写
    NS-SEAT   data/<ag>/memory/recent.md            已登记分身均可 append/prepend
    NS-WS     memory/MEMORY.md                      已登记分身均可 append/prepend
+ 写侧校验（治 M2）：
    --clone 必填（缺失 → CLONE_REQUIRED）
    --actor 与 --clone 一致（不一致 → ACTOR_CLONE_MISMATCH）
    会话-分身绑定：DSH_SESSION_ID 注册分身须 == --clone（不符 → SESSION_CLONE_MISMATCH）
    整文件覆盖 seat/ws（--replace）仅 main 可做（非 main → SEAT_MEMORY_REPLACE_FORBIDDEN；
      是否 main 按 DSH_SESSION_ID → clones.json sid_current 判定，不接受 --clone 自报）
    写他人 clone 文件 → CLONE_MEMORY_FORBIDDEN
    每段首行落签名 <!-- by=<clone> at=<ts> -->（可回溯，防冒充）

用法：
  # 新（命名空间）：分身写自己
  python3 tools/mem-write.py --clone DP --scope clone --append --text "..."
  # 任意已登记分身 append/prepend 写席位记忆（署名自动注入）
  python3 tools/mem-write.py --clone DP --scope seat --append --text "..."
  # main 整文件覆盖席位记忆（replace 仅 main）
  python3 tools/mem-write.py --clone main --scope seat --replace --text "..."
  # main 写工作区事实
  python3 tools/mem-write.py --clone main --scope ws --append --reason "..." --text "..."
  # 旧（--file 指定路径，仍走命名空间校验）
  python3 tools/mem-write.py --clone main --scope seat --file data/chenxiaojiu/memory/recent.md --append --text "..."
  # 读取
  python3 tools/mem-write.py --clone main --scope seat --read

错误码总表（stderr 输出 "mem-write: <CODE> ..."，退出码 2；调用方无需读源码）：
  CLONE_REQUIRED                 缺 --clone（且无 --actor / env DSH_CLONE）
  ACTOR_CLONE_MISMATCH           --actor 与 --clone 不一致（禁止冒充）
  SESSION_CLONE_MISMATCH         本会话注册分身(clones.json sid_current) ≠ --clone
  AG_REQUIRED                    无法为 clone 推导 ag_id（需显式 --ag）
  PATH_DERIVE                    scope 无法推导目标路径
  CLONE_MEMORY_FORBIDDEN         clone 无权写其他分身的 NS-CLONE 文件
  SEAT_MEMORY_REPLACE_FORBIDDEN  非 main 对 seat/ws 整文件覆盖（main 判定按会话注册，不接受 --clone 自报）
"""
import fcntl
import json
import os
import sys
import tempfile
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.environ.get("MEM_WRITE_BASE") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLONES_JSON = os.path.join(BASE, "config/agnet/clones.json")


def die(code: str, msg: str) -> int:
    print(f"mem-write: {code} {msg}", file=sys.stderr)
    return 2


def lock_path(path: str) -> str:
    return os.path.abspath(path) + ".lock"


def atomic_write(path: str, data: str) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".memwrite-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_clone_to_seat() -> dict:
    """clone_id -> seat（ag_id）映射，来自 clones.json（真源）。"""
    try:
        with open(CLONES_JSON, encoding="utf-8") as fh:
            data = json.load(fh)
        mapping = {}
        for c in data.get("clones", []):
            cid = c.get("clone_id")
            seat = c.get("seat") or c.get("instance_of")
            if cid and seat:
                mapping[cid] = seat
        return mapping
    except (OSError, json.JSONDecodeError):
        return {}


def session_clone(sid: str) -> str:
    """sid → clone_id（真源：clones.json 的 sid_current / session_id）。治串台：--clone 不得自报。"""
    if not sid:
        return ""
    try:
        with open(CLONES_JSON, encoding="utf-8") as fh:
            data = json.load(fh)
        for c in data.get("clones", []):
            if c.get("sid_current") == sid or c.get("session_id") == sid:
                return c.get("clone_id", "")
    except (OSError, json.JSONDecodeError):
        pass
    return ""


def resolve_ag(clone: str, scope: str, explicit_ag: str) -> str:
    if explicit_ag:
        return explicit_ag
    env_ag = os.environ.get("DSH_AG", "").strip()
    if env_ag:
        return env_ag
    mapping = load_clone_to_seat()
    if clone in mapping:
        return mapping[clone]
    # 单 AG（无分身维度）：clone 即 ag（如 chenzhengfei）
    if clone == "main" or scope == "clone":
        # 回退：用 clone 名当 ag（仅当 data/<clone>/memory 存在时）
        cand = os.path.join(BASE, "data", clone, "memory")
        if os.path.isdir(cand):
            return clone
    return ""


def classify_path(path: str, ag: str, clone: str) -> str:
    """根据目标路径判定所属命名空间：clone / seat / ws。"""
    ap = os.path.abspath(path)
    seat_file = os.path.abspath(os.path.join(BASE, "data", ag, "memory", "recent.md"))
    ws_file = os.path.abspath(os.path.join(BASE, "memory", "MEMORY.md"))
    clone_file = os.path.abspath(os.path.join(BASE, "data", ag, "memory", "clones", f"{clone}.md"))
    if ap == seat_file:
        return "seat"
    if ap == ws_file:
        return "ws"
    if ap == clone_file:
        return "clone"
    # 在 clones/ 目录下但不是本分身文件
    clone_dir = os.path.abspath(os.path.join(BASE, "data", ag, "memory", "clones"))
    if os.path.commonpath([ap, clone_dir]) == clone_dir:
        return "clone_other"
    return "other"


def derive_path(scope: str, ag: str, clone: str) -> str:
    if scope == "clone":
        return os.path.join(BASE, "data", ag, "memory", "clones", f"{clone}.md")
    if scope == "seat":
        return os.path.join(BASE, "data", ag, "memory", "recent.md")
    if scope == "ws":
        return os.path.join(BASE, "memory", "MEMORY.md")
    return ""


def write_denial(clone: str, ns: str, replace: bool, is_main: bool) -> str:
    """写入权限判定（纯函数，可单测）。返回拒绝错误码；允许返回空串。

    规则（TSK-DEL-0367）：
      - clone_other：永远禁止写他人分身文件。
      - 整文件覆盖（replace）seat/ws：仅 main 可做，非 main 返回
        SEAT_MEMORY_REPLACE_FORBIDDEN。
        is_main 必须由「DSH_SESSION_ID → clones.json sid_current → clone_id」推出，
        不得由 --clone 自报（VP 2026-11-19 要求：自报可绕过）。
      - append/prepend 写 seat/ws：任意已登记分身均可（署名由写入侧注入）。

    返回错误码清单（""=允许写入；完整表见模块顶部「错误码总表」）：
      "CLONE_MEMORY_FORBIDDEN"          —— 写其他分身的 NS-CLONE 文件（ns="clone_other"）
      "SEAT_MEMORY_REPLACE_FORBIDDEN"   —— 非 main 对 seat/ws 整文件覆盖（replace 且 not is_main）
      ""                                —— 允许（append/prepend 一律放行；clone 文件本人可写）
    """
    if ns == "clone_other":
        return "CLONE_MEMORY_FORBIDDEN"
    if replace and ns in ("seat", "ws") and not is_main:
        return "SEAT_MEMORY_REPLACE_FORBIDDEN"
    return ""




def main() -> int:
    ap = _UP()
    ap.add_argument("--clone", default=os.environ.get("DSH_CLONE", ""))
    ap.add_argument("--scope", choices=["clone", "seat", "ws"], default="clone")
    ap.add_argument("--ag", default="")
    ap.add_argument("--file", default="")
    ap.add_argument("--actor", default="")
    ap.add_argument("--reason", default="")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--append", action="store_true")
    mode.add_argument("--prepend", action="store_true")
    mode.add_argument("--replace", action="store_true")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--text")
    args = ap.parse_args()

    # ── 必填校验 + 身份校验 ──
    # 向后兼容：旧调用只传 --actor（如 --actor DP）→ 视同 --clone
    clone = args.clone.strip()
    actor = (args.actor or "").strip()
    if not clone and actor:
        clone = actor
    if not clone:
        return die("CLONE_REQUIRED", "必须提供 --clone（或 --actor / env DSH_CLONE）。分身身份是命名空间边界。")
    if actor and actor != clone:
        return die("ACTOR_CLONE_MISMATCH",
                   f"--actor={actor} 与 --clone={clone} 不一致。禁止冒充其他分身写记忆。")

    # ── 会话-分身绑定校验（2026-11-16 串台事故）──
    # 真源：clones.json sid_current ↔ clone_id。本会话注册分身必须 == --clone，否则拒写。
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    registered = session_clone(sid)
    if registered and registered != clone:
        return die("SESSION_CLONE_MISMATCH",
                   f"本会话(sid_current 注册分身={registered}) 与 --clone {clone} 不符。"
                   f"身份只认 clones.json（sid_current）+ agnet.yaml(L2)，不接受自报。串台写入已拒绝。")

    # ── 推导 ag ──
    ag = resolve_ag(clone, args.scope, args.ag)
    if not ag:
        return die("AG_REQUIRED", f"无法为 clone={clone} 推导 ag_id。请显式传 --ag。")

    # ── 确定目标路径 ──
    if args.file:
        path = args.file
    else:
        path = derive_path(args.scope, ag, clone)
    if not path:
        return die("PATH_DERIVE", f"scope={args.scope} 无法推导路径。")

    # ── 命名空间校验（路径即边界）──
    ns = classify_path(path, ag, clone)
    # VP 裁定（2026-11-05）：单 AG 席位 clone==ag 时允许写 seat（放宽）
    # 新规则（TSK-DEL-0367）：所有已登记分身均可 append/prepend 写 seat/ws 记忆
    # （署名自动注入，不限主分身）；整文件覆盖（--replace）seat/ws 仍仅 main。
    # 是否 main 只认会话注册（registered），不认 --clone 自报（VP 2026-11-19）。
    is_main = (registered == "main")
    denial = write_denial(clone, ns, args.replace, is_main)
    if denial == "CLONE_MEMORY_FORBIDDEN":
        return die("CLONE_MEMORY_FORBIDDEN",
                   f"clone={clone} 无权写其他分身的 NS-CLONE 文件。"
                   f"跨分身结论请写 reports/claims.jsonl（COG claim 层），或请 main 代写。")
    if denial == "SEAT_MEMORY_REPLACE_FORBIDDEN":
        return die("SEAT_MEMORY_REPLACE_FORBIDDEN",
                   f"clone={clone}（会话注册分身={registered or '未登记'}）无权整文件覆盖 "
                   f"NS-{('SEAT' if ns == 'seat' else 'WS')}。整文件 replace 仅 main 可做"
                   f"（按 DSH_SESSION_ID 核，不接受 --clone 自报）；请改用 --append / --prepend。")

    if ns == "other":
        # 允许写其他文件（如 lessons.jsonl），但不属于三层命名空间
        pass


    # ── 读取 ──
    if args.read:
        os.makedirs(os.path.dirname(lock_path(path)), exist_ok=True)
        with open(lock_path(path), "a+") as lk:
            fcntl.flock(lk.fileno(), fcntl.LOCK_SH)
            try:
                sys.stdout.write(open(path, encoding="utf-8").read())
            except FileNotFoundError:
                pass
            finally:
                fcntl.flock(lk.fileno(), fcntl.LOCK_UN)
        return 0

    payload = args.text if args.text is not None else sys.stdin.read()
    if payload == "":
        print("mem-write: 内容为空，未写入", file=sys.stderr)
        return 2

    # ── 签名落盘：每段首行加 <!-- by=<clone> at=<ts> --> ──
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if not ts.endswith(("+0800",)):
        ts = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    sig = f"<!-- by={clone} at={ts} -->"
    body = payload.lstrip("\n")
    if body and not body.startswith("<!-- by="):
        body = sig + "\n" + body
    if not body.endswith("\n"):
        body += "\n"

    lp = lock_path(path)
    os.makedirs(os.path.dirname(lp), exist_ok=True)  # NS-CLONE 文件首次使用时自动创建目录（设计 §3.1 硬规则 2）
    with open(lp, "a+") as lk:
        fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
        try:
            old = ""
            try:
                old = open(path, encoding="utf-8").read()
            except FileNotFoundError:
                old = ""
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            if args.append:
                new = old
                if new and not new.endswith("\n"):
                    new += "\n"
                new += body
            elif args.prepend:
                new = body + old
            else:  # replace
                new = body
            atomic_write(path, new)
            print(f"mem-write: {path}  {len(old.encode())}B -> {len(new.encode())}B  "
                  f"({stamp} by={clone} scope={ns or args.scope})")
        finally:
            fcntl.flock(lk.fileno(), fcntl.LOCK_UN)
    _memory_repo_commit()   # 2026-11-27 总裁令「迁独立仓」：写盘后留独立仓历史
    return 0


def _memory_repo_commit() -> None:
    """记忆层写盘后提交独立仓（2026-11-27 总裁令「迁独立仓」）。失败只提示，不影响已写入内容。"""
    import subprocess
    try:
        subprocess.run(["bash", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                            "memory-repo-commit.sh")],
                       capture_output=True, timeout=20)
    except Exception as e:
        print(f"mem-write: 独立仓提交跳过（不影响写入）：{e}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
