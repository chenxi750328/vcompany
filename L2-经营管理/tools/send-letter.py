#!/usr/bin/env python3
"""发信闸门：**先过 letter-lint，红了就不发**（不是"先发再补"）。

★ 起因（2026-11-29T01:58，我自己的现场）：我跑
      `python3 tools/letter-lint.py --file /tmp/x.md >/dev/null; echo rc=$?; python3 tools/ag-chat.py send …`
  用 `;` 串起来 ⇒ **lint 红了（rc=3）信还是发出去了**，因为 `;` 只管顺序，不管条件。
  ⇒ 判据：**"发信前检查"如果只靠我记着用 `&&`，它就不是闸门，是习惯。**
  本件把"检查"和"发送"合成一个动作：lint 不绿 ⇒ 退出码 3，**一个字节都不发**。

★ arch 2026-11-29T02:39 §四：**一个反复出现的命令行错误，只能用一个"新的单一入口"消灭；
  每消灭一个，那个入口的帮助文本里就必须写着它取代了哪几条手写命令** —— 否则下一个人还会继续手写。
  本件取代（下列写法一律不要再手写）：
    ① `letter-lint …; echo rc=$?; ag-chat send …`   ← `;` 只管顺序，不管条件 ⇒ 红了照发
    ② `letter-lint … && ag-chat send …`             ← 对，但仍要求写的人每次都记得；且 `--wait` 要再抄一遍
    ③ `letter-lint … || exit 1` + 另起一行 send     ← 两行之间可被中间失败穿过去
    ④ `lint | head -1; echo rc=$?`                  ← 读到的是 head 的 rc，不是 lint 的
  ⇒ 只保留一条：`python3 tools/send-letter.py --to <席> --file <md> [--wait N]`（lint 红 ⇒ rc=3，一个字节都不发）

用法：
  python3 tools/send-letter.py --to 陈方弦 --file /tmp/x.md [--wait 20] [--force]
退出码：0 已发（ag-chat 的 0/2/20 都算已投递）｜3 lint 未过（拒发）｜64 用法错
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

TOOLS = os.path.dirname(os.path.abspath(__file__))


def lint(path):
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "letter-lint.py"), "--file", path],
                       capture_output=True, text=True, timeout=300)
    try:
        d = json.loads(r.stdout)
    except Exception:
        return r.returncode, {"parse_error": (r.stdout or r.stderr)[:200]}
    return r.returncode, d


def send(to, text, wait, delivery="defer"):
    # ★ 2026-12-01T05:1x：`--delivery` 必填（无默认值）。信件体量大、多数是"讲完就走"的正式件
    #   ⇒ 缺省 defer（合并投，不打断）；要立刻投请显式传 delivery="direct"。
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "ag-chat.py"), "send",
                        "--delivery", delivery,
                        "--to", to, "--text", text, "--wait", str(wait)],
                       capture_output=True, text=True, timeout=600)
    got = None
    for ln in (r.stdout or "").split("\n"):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                got = json.loads(ln)
            except Exception:
                pass
    return r.returncode, got, (r.stderr or "")[:200]


SEAT_SEND = os.path.join(TOOLS, "seat-send.py")


def recipient_ok(to):
    """★ 自捕（03:32，我踩的）：我为了验证"未知收件人会不会被拒"，
    跑了 `send-letter.py --to x --file <那封信>` —— **结果它把信发出去了**，落到陈方弦的会话（他收到一份重复）。

    根因在 `ag-chat.resolve()`：它把 `seat-send --resolve` 的输出当文本，用正则捞 `session-…` 取最长的一个，
    而 `seat-send` 在解析失败时 **ok:false 但仍把候选列表（含各自的 session）打出来** ⇒
    正则捞到了别人的会话 ⇒ **"解析不出收件人"变成了"发给某个候选"**。
    ⇒ 兜底会让错误看起来像成功（与"分母搬家看起来像重跑一致"同一族）。

    本件是发信闸门，所以在这里 **fail-closed**：先问 seat-send `ok` 是否为 true，不是就拒发。
    底层的 ag-chat.resolve 要不要一起改，属共享接口面，等 arch/VP 定（我不越界改别人的件）。
    """
    try:
        r = subprocess.run([sys.executable, SEAT_SEND, "--resolve", str(to)],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "解析器起不来：%s" % e
    line = (r.stdout or "").strip().splitlines()
    if not line:
        return False, "解析器无输出（不得当作已解析）"
    try:
        info = json.loads(line[-1])
    except ValueError:
        return False, "解析器输出不是 JSON（不得当作已解析）"
    if not info.get("ok"):
        return False, str(info.get("error") or "ok=false")
    return True, ""


def selftest() -> int:
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    g1, w1 = recipient_ok("zzzz-not-a-seat")
    chk("① 反事实：解析不出的收件人 ⇒ 必须拒发（改前会把信发进某个候选的会话）",
        g1 is False, str(w1)[:60])
    g2, _ = recipient_ok("陈方弦")
    chk("② 真跑：可解析的收件人 ⇒ 放行（闸门不是只会拒）", g2 is True)
    import tempfile
    _d = tempfile.mkdtemp(prefix="sl-")
    _p = os.path.join(_d, "red.md")
    open(_p, "w", encoding="utf-8").write("现测 ok=10 bad=0\n")
    rc_lint, _ = lint(_p)
    chk("③ 真跑：裸计数信 ⇒ letter-lint rc=3（本件据此拒发）", rc_lint == 3, "lint_rc=%d" % rc_lint)
    chk("④ 说明文档必须写明它取代了哪几条手写命令（arch §四）",
        "取代" in (__doc__ or "") and "echo rc=$?" in (__doc__ or ""), src="self")
    print("##SENDLETTER_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--to")
    ap.add_argument("--file")
    ap.add_argument("--wait", type=int, default=20)
    ap.add_argument("--force", action="store_true", help="连 lint 红也发（必须给出理由，会打印警告）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.to and a.file):
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS"}, ensure_ascii=False))
        return 64
    _ok, _why = recipient_ok(a.to)
    if not _ok:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_RECIPIENT_UNRESOLVED",
                          "to": a.to, "why": _why,
                          "note": "收件人解析不出 ⇒ 一个字节都不发。"
                                  "（ag-chat.resolve 会从失败输出里正则捞 session，"
                                  "于是『解析不出』会变成『发给某个候选』—— 本闸门就是为堵这条）"},
                         ensure_ascii=False))
        return 64
    text = open(a.file, encoding="utf-8").read()
    if not text.strip():
        print(json.dumps({"rc": 64, "ok": False, "code": "E_EMPTY_FILE"}, ensure_ascii=False))
        return 64
    rc_lint, d = lint(a.file)
    if rc_lint != 0 and not a.force:
        print(json.dumps({
                             "rc": 3,
                             "ok": False,
                             "code": "E_LINT_RED",
                             "lint_rc": rc_lint,
                             "violations": d.get("violations", [])[:10],
                             "note": "信没发。修完再发 —— 或用 --force 显式承担（会打印警告）",
                         },
                         ensure_ascii=False, indent=1))
        return 3
    if rc_lint != 0:
        print("⚠️ --force：lint rc=%d 仍然发送（这不是推荐路径）" % rc_lint, file=sys.stderr)
    rc, got, err = send(a.to, text, a.wait)
    out = {"ok": rc in (0, 2, 20), "rc": rc, "to": a.to, "lint_rc": rc_lint,
           "chat": got, "stderr": err, "stamp": _judge_stamp(__file__).strip("｜")}
    # ★★ 2026-11-29T14:0x：这是**机器接口**（调用方从 stdout 取 chat_id / rc），
    #   `[:1200]` 会把 JSON 剪断 ⇒ 长 stderr 时调用方 `json.loads` 直接失败，
    #   而本件 rc=0 看起来成功。⇒ 完整输出。
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else rc


if __name__ == "__main__":
    sys.exit(main())
