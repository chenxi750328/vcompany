#!/usr/bin/env python3
"""env-wiring-check.py — 环境变量接线检查：**写进去的开关名，有没有人读**

为什么要有它（2026-11-30T21:5x，CTO 的 P0 自测事故）：
  `_test-ag-chat.py` 给子进程设的是 `AG_CHAT_DB=`，而 `ag-chat.py` 读的是 `AG_CHAT_STORE`
  ⇒ **开关根本不存在** ⇒ "临时账本"从没生效 ⇒ 每一轮自测都写进**生产账本**、都真投递给真人，
     累计 170+ 轮唤醒。这个洞没有任何报错：设的人以为自己设了，读的人以为自己读了，
     **中间那一格是静默的**（与 arg-wiring-check 同族：那里是 CLI 参数 dest 无人读）。

判据（三条边界，缺一不可）：
  ① 已知但无用 ⇒ **告知**（名字出现但无人读：本判据的坏项）
  ② 未知 ⇒ 报错（拼错的开关名 ⇒ 就是这一类，测出来就是"设了没人读"）
  ③ 中间那格"静默"不许存在

口径（必须随数一起报，否则不可复算）：
  域 = 给定路径下的 .py/.sh 文本
  "设置方" = `dict(..., NAME=...)` / `{... "NAME": ...}` / `os.environ["NAME"] = ...` / `env["NAME"] = ...`
  "读取方" = `os.environ.get("NAME")` / `os.getenv("NAME")` / `os.environ["NAME"]`（右值）/ `environ.pop("NAME")`
  单位 = **变量名个数**（不是出现次数；一次 setName 与十次 setName 是同一个名字）

用法：
  python3 tools/env-wiring-check.py                  # 默认 tools/ scripts/
  python3 tools/env-wiring-check.py tools/ag-chat.py # 指定件
  python3 tools/env-wiring-check.py --selftest       # 自证（正控 + 负控：拼错名必须被抓住）
  python3 tools/env-wiring-check.py --pattern 'AG_'  # 只查某前缀（默认 AG_）
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 赋值形态：dict(os.environ, AG_X=...)、{"AG_X": ...}、os.environ["AG_X"] = ...
SET_RE_TMPL = r"""(?:
      dict\(\s*(?:os\.)?environ\s*,\s*(?P<a>%s[A-Z0-9_]+)\s*=   # dict(os.environ, NAME=...)
    | (?:os\.)?environ\[\s*["'](?P<c>%s[A-Z0-9_]+)["']\s*\]\s*=   # os.environ["NAME"] = ...
    | \b(?P<d>\w*env\w*)\[\s*["'](?P<e>%s[A-Z0-9_]+)["']\s*\]\s*=    # env["NAME"] = ...（变量名含 env）
)"""
# ★ 收紧（2026-11-30T22:3x 自测）：我第一版把**任何** `NAME=` 都算"设置方"，
#   于是 `AG_BEGIN = ...`（章节标记）、`AG_AUDIT`（占位符）这类**根本不是环境变量**的名字被报成坏项 15 个。
#   判据：**只承认真正进入 environ 的赋值**；否则宁可不报（假阳会让人关掉判据）。
READ_RE_TMPL = r"""(?:
      (?:environ\.get|getenv|environ\.pop|environ\.setdefault)\(\s*["'](?P<a>%s[A-Z0-9_]+)["']
    | environ\[\s*["'](?P<b>%s[A-Z0-9_]+)["']\s*\]
)"""


def _rx(tmpl, pat):
    """★ 自检抓出：我原来把 `%s` 留在 raw 模板里直接 compile ⇒ 正则匹配的是字面量 `%s`，
    于是设置方/读取方**两边都恒空**，正控负控同时红——**判据连"名字"都没读，却长得像在读**。
    这正是本工具要防的那一格，出现在它自己身上。"""
    # 模板里 `%s` 出现多次（每处一根分支）⇒ 用 replace 而不是 % 元组，免得数错个数
    return re.compile(tmpl.replace("%s", re.escape(pat)), re.X)


EXPORT_TMPL = r"""(?:
      ^\s*export\s+(?P<a>%s[A-Z0-9_]+)\s*=          # shell：export NAME=...
    | ^\s*(?P<b>%s[A-Z0-9_]+)=[^\n]*\s(?:python3?|bash|sh|node)\b   # 命令前置赋值：NAME=v python3 ...
)"""
# ★ 第三个假阴（2026-12-01T01:2x，同一次排查）：
#   仓里大量开关是 **shell 里 export** 的（`export AG_ROOT=…`）或**命令前置赋值**（`AG_X=v python3 …`），
#   而我只认 `dict(os.environ, …)` 与 `os.environ[…] =` ⇒ 这些全被算成"无人设" ⇒ 过度报污染。
#   ⇒ 判据：**「没有设置方」这个结论，必须先穷举设置方的形态**（Python 赋值 / dict / environ 下标 / shell export / 命令前置）。


def _dict_environ_kwargs(text, pattern):
    """★ 自测抓出的第二个假阴（2026-12-01T01:1x，VP 提醒"读了但无人设=26 不是无害"）：
    正则只认得 `dict(os.environ, **第一个** kwarg)` ——
    而 `dict(os.environ, AG_CHAT_STORE=x, AG_CHAT_SESSIONS=y, AG_CHAT_SEAT_SEND=z)` 里
    **第二、三个 kwarg 前面是逗号不是 `dict(os.environ,`** ⇒ 它们被当成"无名" ⇒ 假阴。
    ⇒ 改成括号配对扫描：`dict(` 起、配对 `)` 止，体内含 `environ` 就把它**所有** `NAME=` 都算设置方。"""
    out = set()
    i = 0
    while True:
        j = text.find("dict(", i)
        if j < 0:
            break
        depth, k = 0, j + 4
        while k < len(text):
            if text[k] == "(":
                depth += 1
            elif text[k] == ")":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        body = text[j: k]
        if "environ" in body:
            for m in re.finditer(r"(?:^|[,(\s])\s*(" + re.escape(pattern) + r"[A-Z0-9_]+)\s*=", body):
                out.add(m.group(1))
        i = j + 5
    return out


def scan(paths, pattern="AG_"):
    set_re, read_re = _rx(SET_RE_TMPL, pattern), _rx(READ_RE_TMPL, pattern)
    exp_re = re.compile(EXPORT_TMPL.replace("%s", re.escape(pattern)), re.X | re.M)
    set_map, read_set, optional_read = {}, set(), set()
    for p in paths:
        try:
            text = open(p, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        for m in exp_re.finditer(text):
            _nm = m.group("a") or m.group("b")
            if _nm:
                set_map.setdefault(_nm, set()).add(p)
        for _nm in _dict_environ_kwargs(text, pattern):
            set_map.setdefault(_nm, set()).add(p)
        for m in set_re.finditer(text):
            name = m.group("a") or m.group("c") or m.group("e")
            if name:
                set_map.setdefault(name, set()).add(p)
        for m in read_re.finditer(text):
            name = m.group("a") or m.group("b")
            if not name:
                continue
            read_set.add(name)
            # ★ 第四个假阴（2026-12-01T01:2x）：`os.environ.get("X", 默认)` 或 `get("X") or 默认`
            #   是**可选覆盖**，无人设完全正常 ⇒ 不能算 dormant。只有"必需读取"无人设才是死的判据。
            tail = text[m.end(): m.end() + 40]
            if re.match(r"\s*,", tail) or re.match(r"\s*\)\s*or\s", tail):
                optional_read.add(name)
    set_map = {k: v for k, v in set_map.items() if k.startswith(pattern)}
    read_set = {k for k in read_set if k.startswith(pattern)}
    optional_read = {k for k in optional_read if k.startswith(pattern)}
    scan.optional = optional_read
    return set_map, read_set


def expand(args):
    out = []
    for a in args or ["tools", "scripts"]:
        p = a if os.path.isabs(a) else os.path.join(ROOT, a)
        if os.path.isdir(p):
            for dirpath, _dn, fns in os.walk(p):
                for fn in fns:
                    if fn.endswith((".py", ".sh")):
                        out.append(os.path.join(dirpath, fn))
        elif os.path.isfile(p):
            out.append(p)
    return sorted(out)


def selftest():
    """正控：读方存在 ⇒ 不算坏项。负控：**拼错名字**（设 A 读 B）⇒ 必须坏，且必须点名 A。"""
    import tempfile
    ok = True
    t = tempfile.mkdtemp(prefix="env-wiring-")
    reader = os.path.join(t, "reader.py")
    open(reader, "w", encoding="utf-8").write(
        "import os\nX = os.environ.get('AG_CHAT_STORE') or 'default'\n")
    good = os.path.join(t, "good.py")
    open(good, "w", encoding="utf-8").write(
        "import os\nenv = dict(os.environ, AG_CHAT_STORE='/tmp/x')\n")
    bad = os.path.join(t, "bad.py")
    open(bad, "w", encoding="utf-8").write(
        "import os\nenv = dict(os.environ, AG_CHAT_DB='/tmp/x')\n")   # ← 拼错：无人读 AG_CHAT_DB

    s1, r1 = scan([reader, good])
    g1 = "AG_CHAT_STORE" in r1 and not (set(s1) - r1)
    ok = ok and g1
    print(f"  {'✅' if g1 else '❌'} 正控：设置方与读取方同名 ⇒ 无坏项（设={sorted(s1)}｜读={sorted(r1)}）")

    s2, r2 = scan([reader, bad])
    unread = sorted(set(s2) - r2)
    g2 = unread == ["AG_CHAT_DB"]
    ok = ok and g2
    print(f"  {'✅' if g2 else '❌'} 负控：拼错名（设 AG_CHAT_DB、无人读）⇒ 必须坏并点名（坏项={unread}）")

    # 反向负控：改回正确名字 ⇒ 坏项消失（证明这条判据真的在读名字，不是恒红）
    open(bad, "w", encoding="utf-8").write(
        "import os\nenv = dict(os.environ, AG_CHAT_STORE='/tmp/x')\n")
    s3, r3 = scan([reader, bad])
    g3 = not (set(s3) - r3)
    ok = ok and g3
    print(f"  {'✅' if g3 else '❌'} 反向负控：把拼错名改回正确名 ⇒ 坏项消失（否则判据恒红=废话）")

    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--pattern", default="AG_")
    # ★ 白名单必须带声明锚（与 dup-heading-check 同一纪律）：
    #   本件自证夹具里**故意**写了拼错的名字（负控），若不给白名单，本工具会在自己身上永久判红。
    #   无锚的白名单 = 把红关掉；带锚 = 承认这个坏项存在并锁定它。
    ap.add_argument("--accept", action="append", default=[],
                    help='形如 "AG_X=为什么可以不算坏项"（必须带原因，否则 rc=3）')
    ap.add_argument("--selftest", action="store_true")
    # ★ VP 2026-12-01T01:1x：`读了但无人设` 不是无害 —— 它意味着这些开关由外部供给；
    #   若外部（systemd/profile）也没有，那条判据就是 **dormant 且没人知道**。
    ap.add_argument("--external", action="store_true",
                    help="把「读了但无人设」的名字拿去外部源（systemd user units / profile.d / environment.d / bashrc）核："
                         "两边都没有 ⇒ DORMANT_ENV")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    files = expand(a.paths)
    if not files:
        print(f"UNJUDGEABLE:DATA_MISSING 给定路径下没有 .py/.sh ⇒ **本节一个变量都没被检查**"
              f"（这不是『0 个坏项』，也不是『通过』）", file=sys.stderr)
        return 2
    set_map, read_set = scan(files, a.pattern)
    unread = {k: v for k, v in set_map.items() if k not in read_set}
    accepted, bad_accept = {}, []
    for spec in a.accept:
        name, _, why = spec.partition("=")
        if not why.strip():
            bad_accept.append(name)
            continue
        accepted[name.strip()] = why.strip()
    if bad_accept:
        print(f"E_ACCEPT_NO_ANCHOR:{bad_accept} 白名单缺声明锚（无出处=把红关掉；有出处=承认缺陷并锁定）",
              file=sys.stderr)
        return 3
    unread_all = dict(unread)
    unread = {k: v for k, v in unread.items() if k not in accepted}
    unset = sorted(read_set - set(upper for upper in set_map))
    print(f"[summary] 域={len(files)} 件｜前缀={a.pattern}｜**设置方名字={len(set_map)}**｜读取方名字={len(read_set)}"
          f"｜**设了但无人读={len(unread)}**｜读了但无人设={len(unset)}（单位=变量名个数，不是出现次数）")
    for name, why in sorted(accepted.items()):
        if name in unread_all:
            print(f"ACCEPTED:{name}（按声明锚豁免，**不计入坏项但必须可见**）原因={why}")
        else:
            print(f"ACCEPT_STALE:{name}（声明锚还在，但该名字已不是坏项 ⇒ 白名单该删，否则它会掩盖将来同名的新缺陷）")
    for name in sorted(unread):
        where = sorted(os.path.relpath(p, ROOT) for p in unread[name])[:3]
        print(f"E_ENV_SET_BUT_UNREAD:{name}（被设置于 {where}，但全仓没有读取方 ⇒ "
              f"**设的人以为设了，读的人以为自己读了，中间是静默的**）")
    if unset:
        print("INFO_ENV_READ_BUT_UNSET（不判红：可能是外部环境/运维注入）：" + "｜".join(unset[:8]))
    rc3 = 3 if unread else 0
    if a.external and unset:
        import glob
        _srcs = (glob.glob(os.path.expanduser("~/.config/systemd/user/*"))
                 + [os.path.expanduser(x) for x in ("~/.profile", "~/.bashrc")]
                 + glob.glob(os.path.expanduser("~/.config/environment.d/*.conf"))
                 + glob.glob("/etc/profile.d/*.sh"))
        _txt = ""
        for _p in _srcs:
            if os.path.isfile(_p):
                try:
                    _txt += open(_p, encoding="utf-8", errors="ignore").read()
                except OSError:
                    pass
        print(f"[external] 外部源={len([x for x in _srcs if os.path.isfile(x)])} 件"
              f"（systemd user units / profile / bashrc / environment.d / profile.d）")
        _opt = getattr(scan, "optional", set())
        _dorm = [n for n in unset if n not in _txt and n not in _opt]
        _opt_n = len([n for n in unset if n not in _txt and n in _opt])
        print(f"[external] 其中**带默认值的可选覆盖**（无人设属正常）= {_opt_n}｜**必需读取却无处设** = {len(_dorm)}")
        for n in _dorm:
            print(f"DORMANT_ENV:{n}（仓内无人设 + 外部源也没有 ⇒ 读它的判据是 **dormant 且没人知道**）")
        if _dorm:
            rc3 = max(rc3, 1)
    return rc3


if __name__ == "__main__":
    sys.exit(main())
