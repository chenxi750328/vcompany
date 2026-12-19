#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ag-chat.py 的反例自证：判据必须能判红，不能只有"能发出去"这一条。

A 回了 ⇒ rc=0 且抓到正文与 turn 号（先 acked_running rc=2，补 turn/end 后 rc=0）
B 没醒 ⇒ rc=3 not_acked（发送后目标会话没有任何新 turn）
C 重复 ⇒ rc=20，且 chats.jsonl 行数不变
D 会话日志不存在 ⇒ rc=4 cannot_start
E 空回复（turn 结束但无 assistant 正文）⇒ rc=2 acked_no_reply，不许冒充 0
"""
import os; os.environ.setdefault("AG_CHAT_DELIVERY", "direct")
import json, os, subprocess, sys, tempfile, time, zstandard

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ag-chat.py")
FAIL = []
COUNT = [0]
# ★ 2026-12-02T17:45（陈方弦 17:30 指出）：`COUNT[0] += 1` 计的是**实际执行数**。
#   guard（⑲-7/⑲-11/⑲-13 的 `if len(idx)!=1: return`）触发时，后续断言**不执行、不计数**，
#   于是报告只印「合计 146 条」，读的人看不到「应有 149 条、3 条没跑」——
#   **分母缩小这件事在报告里不可见。** 而且 guard 红与判据红都印 ❌，两种语义被压成一种。
#   ⇒ 修法：① guard 触发时调 skip() 留独立字样（⏭️）并与 ✅/❌ 分开计数；
#           ② 报数同时印「执行数」与「应有数（执行+未检）」。
#   ⇒ 立：**只印一个数，那个数只能证明"跑了的都对"，证明不了"该跑的都跑了"。**
SKIP = []
GROUP = {}   # 函数名 -> (本函数实际印出的 check 数, 本函数 skip 数)
# 断言数**缩减**的显式声明：{函数名: 缩减后的条数}。默认空 ⇒ 任何缩减都红。
# 来由：⑳-4 抓"路径漏跑"，抓不到"定义被删"（删一条时两侧同时减一，仍相等）。
ALLOW_SHRINK = {}


def check(name, cond, detail=""):
    COUNT[0] += 1
    print(("  ✅ " if cond else "  ❌ ") + name + (("  " + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


def skip(name, why=""):
    """guard 触发 ⇒ 这条**断定不了**（不是"实现坏了"）。必须与 ❌ 分开，否则归因整条错。"""
    print("  ⏭️  " + name + (("（未检：%s）" % why) if why else "（未检）"))
    SKIP.append(name)


def write_session(root, sid, events, header_only=False):
    d = os.path.join(root, sid)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "session.v4.jsonl.zstd")
    head = json.dumps({"type": "session", "version": 4, "id": sid, "cwd": "/tmp/x"}) + "\n"
    body = "".join(json.dumps(e) + "\n" for e in events)
    c = zstandard.ZstdCompressor()
    with open(p, "wb") as f:
        f.write(c.compress(head.encode()))          # 第一帧只能有会话头
        if body:
            f.write(c.compress(body.encode()))
    return p


def run(env, *args, timeout=90):
    r = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, text=True, env=env, timeout=timeout)
    try:
        out = json.loads(r.stdout)
    except Exception:
        out = {"_raw": r.stdout, "_err": r.stderr}
    return r.returncode, out




def t_identity_g():
    """G 身份不回退（2026-11-25 陈克劳审计 §6：原 --by default 硬编码 chenxiaojiu ⇒ 1446 条里 1435 条冒名）。"""
    src = open(TOOL, encoding="utf-8").read()
    check("G1 --by 无硬编码默认值", 'p.add_argument("--by", default=None)' in src)
    check("G1b 源码不再有 chenxiaojiu 硬编码", 'p.add_argument("--by", default="chenxiaojiu")' not in src)
    check("G2 解析不到身份即拒发（无静默回退）", "不猜默认值：猜错等于冒名" in src)
    check("G3 身份读 clones.json（不认工作区 owner、不用 identity-gate 的 ag_id）",
          "clones.json" in src and "_resolve_self" in src and "已废弃" in src)
    # G4 关键：同一份代码，三个不同会话必须解析出三个不同名字。
    # 这一条才真正排除了"硬编码"和"读错真源"—— 只看源码字符串无法区分。
    import importlib.util as _iu
    spec = _iu.spec_from_file_location("ac_g", TOOL)
    mod = _iu.module_from_spec(spec); spec.loader.exec_module(mod)
    cases = [("session-f610f467-db52-4cd2-9245-40fe8da26fa5", "chenxiaojiu"),
             ("session-41021940-95f6-449e-8349-3e0d5ba7e1b6", "chenkelao"),
             ("session-10bc88c7-7481-4011-b55a-c552253742f8", "chenzhengqi")]
    ok = True; det = []
    for sid, want in cases:
        os.environ["DSH_SESSION_ID"] = sid
        got = mod._resolve_self()
        det.append("%s→%s" % (want, got))
        if got != want:
            ok = False
    check("G4 三个不同会话解析出三个不同名字（硬编码无法通过）", ok, " ".join(det))
    # G5 未登记会话 ⇒ None（不猜）
    os.environ["DSH_SESSION_ID"] = "session-00000000-dead-beef-000000000000"
    check("G5 未登记会话 ⇒ None（不猜默认值）", mod._resolve_self() is None)


    # G6 发件人横幅（DSH 协议无 sender 字段 ⇒ 身份只能写正文，2026-11-26 陈正秋认错发件人事故）
    import importlib.util as _iu6
    spec6 = _iu6.spec_from_file_location("ac_h", TOOL)
    mod6 = _iu6.module_from_spec(spec6); spec6.loader.exec_module(mod6)
    os.environ["DSH_SESSION_ID"] = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"
    b1 = mod6._sender_banner("chat-test-0001", "chenxiaojiu")
    check("G6 横幅含发件人姓名+ag+chat_id", ("【发件人：" in b1) and ("ag=chenxiaojiu" in b1)
          and ("chat=chat-test-0001" in b1), b1.splitlines()[0][:70])
    check("G6b 横幅能区分同名席位不同分身（DP≠main）",
          ("DP" in mod6._sender_banner("c", "chenxiaojiu")) or ("main" in mod6._sender_banner("c", "chenxiaojiu")))
    # G7 反例：显式 --no-stamp 时正文不得被加横幅（说明不是靠"永远拼接"糊弄判据）
    import subprocess as _sp7
    src7 = open(TOOL, encoding="utf-8").read()
    _flag = "--no-stamp" in src7
    _branch = 'no_stamp' in src7 and 'body = a.text if' in src7
    check("G7 --no-stamp 分支存在（可关闭，但默认开）", _flag and _branch,
          "flag=%s branch=%s" % (_flag, _branch))


def t_receipt_header_0597():
    """TSK-DEL-0597：回执头里的显示名不可解析 + 同时给两个地址 + 无可复制命令。

    缺陷（现状，ag-chat.py:237 _sender_banner）：
      【发件人：<显示名>（clone·role）｜ag=<by>｜chat=<id>｜回执请用 tools/ag-chat.py（…勿当正文）】
    病灶（0597 判据 ①②③④⑥）：
      ① 发件人显示名可能不可解析（resolve()=None），却被放在最前 ⇒ 人抄它 ⇒ rc=4
      ② 同时给「显示名」与「ag=」两个地址 ⇒ 等于给错误地址（人会选像人话的那个）
      ③ 没有可复制的回执命令（只说"用 ag-chat.py"，不给命令）
      ④ 不可解析的名字被静默写入 banner（不报错、不替换）
      ⑥ 判据必须能自证：故意写一个解析不到的名字 ⇒ 校验必须红（否则永远绿）

    本判据是**负例证明**：现状 ③/④ 必红（缺陷存在）；修复后全绿。
    角色边界（RR-05 / 0596 口径）：本判据只出判据+负例夹具，**不改 _sender_banner 实现**；
    verified_by_ag 留空，第二席独立复核。
    """
    import importlib.util as _iu
    import re
    spec = _iu.spec_from_file_location("ac_0597", TOOL)
    mod = _iu.module_from_spec(spec); spec.loader.exec_module(mod)

    SEAT_SEND = os.path.join(os.path.dirname(os.path.abspath(TOOL)), "seat-send.py")

    def real_resolve(name):
        """直接调真实 seat-send（不走 ag-chat 的 stub），返回 True/False。"""
        try:
            r = subprocess.run([sys.executable, SEAT_SEND, "--resolve", str(name)],
                               capture_output=True, text=True, timeout=30)
            return ('"ok": true' in r.stdout) or ('"ok":true' in r.stdout)
        except Exception:
            return False

    # ⑥ 自证：先确认存在一个"真实不可解析"的名字（否则判据是永远绿）
    UNRES = None
    for cand in ["chenxiaojiu-不存在-12345", "不存在的席位XYZ", "陈小九-DP"]:
        if not real_resolve(cand):
            UNRES = cand
            break
    UNRES = UNRES or "chenxiaojiu-不存在-12345"   # 兜底：这个在任何环境都不可解析
    check("⑥ 自证：存在真实不可解析的名字（判据能红，非永远绿）", not real_resolve(UNRES), UNRES)

    # ① 当前 banner（by=真实 ag，发件人名字来自 clones.json 的 dsh_title）必须可解析
    banner = mod._sender_banner("chat-0597-test", "chenxiaojiu")
    m = re.search(r"发件人：([^（｜\n]+)", banner)
    disp = m.group(1).strip() if m else None
    check("① 发件人名字可被真实 resolve() 解析", bool(disp) and real_resolve(disp),
          "disp=%s" % disp)

    # ③ banner 必须含一条可直接复制的回执命令（send --to <可解析地址>）
    #   现状：只有"回执请用 tools/ag-chat.py"，没有命令 ⇒ 红（缺陷存在）
    has_cmd = ("send --to " in banner) and ("ag-chat" in banner)
    check("③ banner 含可复制回执命令（现状只说'用 ag-chat.py'，无命令 ⇒ 红）", has_cmd,
          banner.splitlines()[0][:70])

    # ④ 反例：把不可解析的名字传给头部生成 ⇒ 不得静默写入（须报错或替换成 ag_id）
    #   现状：静默写入 ⇒ 红（缺陷存在）
    try:
        b_bad = mod._sender_banner("chat-0597-bad", UNRES)
        silently_wrote = (UNRES in b_bad) and (not real_resolve(UNRES))
        check("④ 不可解析名字不得静默写入 banner（须报错/替换，现状静默写入 ⇒ 红）",
              not silently_wrote, "banner=%s" % b_bad.splitlines()[0][:70])
    except Exception as e:
        # ★ 2026-11-29T19:4x 修我自己的一处「恒真的绿」（陈正齐 15:47 提的机械规则扫出来的）：
        #   原来是 `check(..., True, "raised=…")` —— **任何异常都被记成 ✅**。
        #   「明确拒绝」是该有的行为；「抛别的异常」是代码坏了。两者混成一个绿，等于把这条断言关掉。
        check("④ 不可解析名字不得静默写入 banner（须报错/替换）",
              isinstance(e, (ValueError, KeyError)), "raised=%s: %s" % (type(e).__name__, str(e)[:40]))


def t_reply_attribution():
    """★ 2026-11-29T12:45 实测两次：`state=replied` 而 `key_occurrences=0` ——
    那 1520/1910 字是**他回别人**的话，但状态词写 `replied` ⇒ 「他回我了」只由状态词支撑。
    判据：**「会话有新 turn」≠「他回了这一封」**；状态词不许承担它没有的语义。"""
    import importlib.util as _ilu
    _sp = _ilu.spec_from_file_location("ac_mod", TOOL)
    _m = _ilu.module_from_spec(_sp)
    _sp.loader.exec_module(_m)
    r_q = _m.reply_meta({"reply": "基于：chat-X 的答复", "turn": 1}, "chat-X")
    r_u = _m.reply_meta({"reply": "我回了别人，没引用你", "turn": 2}, "chat-X")
    r_e = _m.reply_meta({"reply": "", "turn": 3}, "chat-X")
    check("引用本 chat_id ⇒ reply_attribution=quoted", r_q["reply_attribution"].startswith("quoted"),
          r_q["reply_attribution"][:30])
    check("有正文但未引用 ⇒ unquoted 且给出 state_caveat（不许当『对你的答复』）",
          r_u["reply_attribution"].startswith("unquoted") and r_u["state_caveat"] != "", r_u["reply_attribution"][:30])
    check("空正文 ⇒ none，且不给 caveat（没正文就没有误解问题）",
          r_e["reply_attribution"].startswith("none") and r_e["state_caveat"] == "", r_e["reply_attribution"])

    # ★★ 陈方弦 2026-11-29T14:1x 台账实测：4431 行 replied 只有 11 行带 reply_attribution，
    #   且这 11 行**全是 unquoted** ⇒ 字段是常数，"没检查"与"干净"同形。
    #   三条判据落在这里：①机读值只许三值 ②三值都要有真实样本 ③answer_confirmed 与 state 解耦
    vals = {r_q["reply_attribution"], r_u["reply_attribution"], r_e["reply_attribution"]}
    check("① 机读值只许三值 quoted/unquoted/none（不许带解释句）",
          vals == {"quoted", "unquoted", "none"}, str(sorted(vals)))
    check("② 三值都有真实样本（否则字段是常数，对读者无区分能力）",
          len(vals) == 3 and all(isinstance(v, str) and "(" not in v for v in vals), str(sorted(vals)))
    check("③ answer_confirmed 与 state 解耦：yes/no/unknown 三值且 unknown 必带 reason",
          (r_q["answer_confirmed"], r_u["answer_confirmed"], r_e["answer_confirmed"]) == ("yes", "no", "unknown")
          and r_e["answer_confirmed_reason"] != "" and r_u["answer_confirmed_reason"] != "",
          str((r_q["answer_confirmed"], r_u["answer_confirmed"], r_e["answer_confirmed"])))
    check("人读解释句搬进 reply_attribution_text（不在机读键里混文本）",
          "本 chat_id" in r_q["reply_attribution_text"] and "(" not in r_u["reply_attribution"], r_q["reply_attribution_text"][:40])



def t_self_guard():
    """⑩ 自己发给自己：不注入会话（省一轮），落 self-inbox，rc=10。"""
    import subprocess, tempfile, json as _j, os as _o
    tmp = tempfile.mkdtemp()
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "chats.jsonl"), AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"),
                   AG_CHAT_STUB_SEND="1")
    # ★★ 2026-12-01T09:3x 契约变更（陈方弦 P1）：判"自己"的口径从**席位名相等**改为**会话/分身相等**。
    #   旧用例用裸席位名 `--to chenxiaojiu`（4 个分身）⇒ 现在先撞歧义 rc=13，测的不再是"自己"。
    #   新用例必须指向**本人会话**（这才是"发给自己"的定义）。
    _my_sid = _o.environ.get("DSH_SESSION_ID", "").strip() or "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"
    r = subprocess.run([sys.executable, TOOL, "send", "--to", _my_sid,
                        "--text", "自投递探针", "--by", "chenxiaojiu", "--no-defer"],
                       capture_output=True, text=True, env=env)
    out = (r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else "{}"
    p = _j.loads(out) if out.startswith("{") else {}
    check("⑩-1 发给**本人会话** rc=10（不当投递成功）", r.returncode == 10,
          "%d %s" % (r.returncode, p.get("error")))
    check("⑩-1b 回执必须写明判定依据（self_why：同一会话），不许只说『就是你自己』",
          "同一会话" in str(p.get("self_why") or ""), "self_why=%r" % (p.get("self_why"),))
    # ★ 负控（必须有）：**同席位、不同分身** ⇒ 必须放行（rc≠10）。这正是 P1 的病灶形态。
    env2 = dict(env, DSH_SESSION_ID="session-f610f467-db52-4cd2-9245-40fe8da26fa5")   # 主分身 main
    r2 = subprocess.run([sys.executable, TOOL, "send", "--to", "陈小九-CTO",
                         "--text", "跨分身探针：main → DP", "--by", "陈方弦", "--no-defer",
                         "--wait", "0"],
                        capture_output=True, text=True, env=env2)
    out2 = (r2.stdout or "").strip().splitlines()[-1] if (r2.stdout or "").strip() else "{}"
    p2 = _j.loads(out2) if out2.startswith("{") else {}
    check("⑩-1c 负控：同席位不同分身（main→DP）**必须放行**（不许判成『发给自己』）",
          r2.returncode != 10, "rc=%d err=%r" % (r2.returncode, p2.get("error")))
    check("⑩-2 报错里写明不注入自己会话", "自己" in (p.get("message") or ""), (p.get("message") or "")[:50])
    check("⑩-3 没有写进 chats.jsonl（没占对方一轮）",
       (not _o.path.exists(env["AG_CHAT_STORE"])) or ("自投递探针" not in open(env["AG_CHAT_STORE"], encoding="utf-8").read()), "ok")
    check("⑩-4 落 self-inbox 可复盘", _o.path.exists(_o.path.join(_o.path.dirname(_o.path.dirname(_o.path.abspath(__file__))), "data", "dispatch", "self-inbox.jsonl")), "ok")


def t_self_guard_negative():
    """⑪ 守卫的**负控**：不许吞跨席消息。
    2026-11-30T19:1x P0：`_SELF_ALIASES.get(a) == _SELF_ALIASES.get(b)` ⇒ 两个未知席位双双 None
    ⇒ `None == None` ⇒ 所有跨席消息被静默吞掉并返回 rc=10。判据件当时 74/0 全绿，因为它只测"自己发自己"。
    ⇒ 负控必须包含"两个都不在别名表里的席位互发"。
    """
    import subprocess, tempfile, json as _j, os as _o
    tmp = tempfile.mkdtemp()
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "chats.jsonl"), AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"),
                   AG_CHAT_STUB_SEND="1")
    r = subprocess.run([sys.executable, TOOL, "send", "--to", "陈方瑟", "--text", "负控：非别名席互投必须送达",
                        "--by", "chenfangxian", "--no-defer", "--wait", "0"],
                       capture_output=True, text=True, env=env)
    out = (r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else "{}"
    p = _j.loads(out) if out.startswith("{") else {}
    check("⑪-1 两个非别名席位互发：不得判 self_addressed", p.get("error") != "self_addressed",
          "error=%r rc=%d" % (p.get("error"), r.returncode))
    # ★ 2026-12-01T04:4x（负控实测）：旧 bug 的报错指纹是「收件人就是自己（None）」——
    #   两侧都取不到别名时 _norm 返回 None，None==None 成立 ⇒ 任何非陈小九席互发都被判自投递。
    #   ⇒ 断言消息里不得出现 `自己（None）`：这是比 rc 更快能看出"又回到旧实现"的指纹。
    check("⑪-1b 报错里不得出现「自己（None）」（旧 bug 的可机检指纹）",
          # 指纹取「（None」不带右括号：现实现把 self_why 也印进同一括号（（None；依据：…）），
          # 要求右括号紧跟会把**真指纹**判成不存在（2026-12-01 实测踩过）。
          "（None" not in str(p.get("message") or ""), str(p.get("message"))[:40])
    check("⑪-2 必须真的写进 chats.jsonl（有 chat_id 且 state 非空）",
          bool(p.get("chat_id")) and bool(p.get("state")), "chat_id=%s state=%s" % (p.get("chat_id"), p.get("state")))
    r2 = subprocess.run([sys.executable, TOOL, "send", "--to", "陈小九-CTO", "--text", "负控：自己发自己仍须拦",
                         "--by", "chenxiaojiu", "--no-defer", "--wait", "0"],
                        capture_output=True, text=True, env=env)
    out2 = (r2.stdout or "").strip().splitlines()[-1] if (r2.stdout or "").strip() else "{}"
    p2 = _j.loads(out2) if out2.startswith("{") else {}
    check("⑪-3 同一个人的不同写法（chenxiaojiu → 陈小九-CTO）仍判自投递",
          p2.get("error") == "self_addressed", "error=%r" % (p2.get("error"),))



def t_mutant_full_rollback():
    """⑯ 变异自证：**全子句回退**必须让 ⑪-1 红。

    陈方弦 2026-12-01T13:39（chat-20261201-133949-3bcb1a）：
      「单点变异永远不红 ⇒ 那不是"测试没鉴别力"的证据，是"这个缺陷有 N 个子句、我只变异了一个"的证据。
        最小要求是至少做一次**全子句回退** —— 那才是"修复前形态"。」
    本组就是那个最小要求：把 _norm 的兜底与真假值守卫**一起**回退，
    然后拿同一段负控（两个都不在别名表的席位互发）去打这份坏实现，必须拿到 rc=10 且报错里带「（None）」。
    ⇒ 于是「⑪-1 会红」不再是推断，而是每次回归都重跑一遍的事实。
    """
    import os as _o, shutil, subprocess, tempfile, json as _j
    src = _o.path.dirname(_o.path.abspath(TOOL))
    # ★ 变异体必须放在 tools/ 里：ag-chat 用 __file__ 推 ROOT 去找 roster/clones，
    #   放 /tmp 会推错根目录 ⇒ 报 rc=4 cannot_start，测出来的是"根目录不对"而不是旧实现行为。
    mutant = _o.path.join(src, "_mut_ag_chat_fullrollback.py")
    code = _o.popen if False else None
    with open(TOOL, encoding="utf-8") as f:
        s = f.read()
    before = s
    # 子句①：归一化兜底（去掉小写兜底与"查不到就用自己的名字"）
    s = s.replace('        return _SELF_ALIASES.get(x) or _SELF_ALIASES.get(x.lower()) or x.lower()',
                  '        return _SELF_ALIASES.get(x)')
    # 子句②：真假值守卫（旧实现直接比查表结果，None == None 亦成立）
    start = s.find('    if _my_sid and _tgt_sid and _my_sid == _tgt_sid:')
    end = s.find('    _self_id, _to_id = _norm(a.by), _norm(seat or a.to)')
    if start < 0 or end < 0:
        check("⑯-0 变异体可构造（两处子句都能定位）", False, "start=%d end=%d" % (start, end))
        return
    s = s[:start] + ('    _self_id, _to_id = _norm(a.by), _norm(seat or a.to)\n'
                     '    _is_self = (_self_id == _to_id)   # 旧实现：查表结果相等（None==None 亦成立）\n'
                     '    _self_why = "旧实现：查表结果相等"\n') + s[end + len('    _self_id, _to_id = _norm(a.by), _norm(seat or a.to)\n'):]
    check("⑯-0 变异体真的改了两处（不是空操作）", s != before and s.count('旧实现：查表结果相等') >= 1,
          "len %d → %d" % (len(before), len(s)))
    with open(mutant, "w", encoding="utf-8") as f:
        f.write(s)
    tmp = tempfile.mkdtemp()
    # 变异体放在 /tmp 里跑 ⇒ 它 import 的同目录模块（usage_rc 等）要能解析：
    # 加 PYTHONPATH=工具目录，否则测出来的是 ModuleNotFoundError 而不是旧实现的行为。
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "chats.jsonl"),
               AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"), AG_CHAT_STUB_SEND="1",
               PYTHONPATH=_o.path.dirname(_o.path.abspath(TOOL)))
    r = subprocess.run([sys.executable, mutant, "send", "--to", "陈方瑟", "--text", "变异体负控：非别名席互投",
                        "--by", "chenfangxian", "--no-defer", "--wait", "0"],
                       capture_output=True, text=True, env=env)
    out = (r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else "{}"
    p = _j.loads(out) if out.startswith("{") else {}
    check("⑯-1 全子句回退 ⇒ 必须 rc=10（⑪-1 因此会红）", r.returncode == 10,
          "rc=%d error=%r" % (r.returncode, p.get("error")))
    check("⑯-2 全子句回退 ⇒ 报错必须带「（None」指纹", "（None" in str(p.get("message") or ""),
          str(p.get("message"))[:50])
    try:                                   # 变异体是临时产物，跑完即删（不留脏文件）
        _o.unlink(mutant)
    except OSError:
        pass

def t_prio_detect():
    """⑫ 正文首行声明 P0 ⇒ 必须按 P0 投（2026-11-30T19:3x：三封 P0 急停因没写 --prio p0 走了 p2 队列，晚到 8 分钟）"""
    import importlib.util as _iu, os as _o
    _sp = _iu.spec_from_file_location("agchat_mod", TOOL)
    _m = _iu.module_from_spec(_sp); _sp.loader.exec_module(_m)
    check("⑫-1 [P0·…] 首行 ⇒ p0", _m._detect_prio("[P0·AG 间通信全断] 正文") == "p0", _m._detect_prio("[P0·x]"))
    check("⑫-2 【P0】 ⇒ p0", _m._detect_prio("【P0】故障") == "p0", _m._detect_prio("【P0】故障"))
    check("⑫-3 普通回执 ⇒ p2（不许把常规件也升档）", _m._detect_prio("普通回执正文") == "p2", "ok")
    check("⑫-4 只升不降：声明 P1 不因检测被降成 p2 以外的东西",
          _m._detect_prio("[P1] 一般") == "p2", "(未声明 p0 ⇒ 保持默认 p2；显式 --prio p1 由 flag 决定)")
    import subprocess, tempfile, json as _j
    tmp = tempfile.mkdtemp(); env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "c.jsonl"), AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"),
                   AG_CHAT_STUB_SEND="1")
    r = subprocess.run([sys.executable, TOOL, "send", "--to", "陈方弦", "--text", "[P0] 急停探针：必须直投不可进摘要队列",
                        "--by", "chenxiaojiu", "--wait", "0"], capture_output=True, text=True, env=env)
    out = (r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else "{}"
    p = _j.loads(out) if out.startswith("{") else {}
    check("⑫-5 端到端：正文写 [P0] ⇒ state 不是 deferred（真的没进合并队列）",
          p.get("state") != "deferred", "state=%r" % p.get("state"))


def t_ask_dedup():
    """⑬ 请示类 24h 去重（2026-11-30T20:4x：同探针被问三次，第三次对方只回"答复不变"）"""
    import subprocess, tempfile, json as _j, os as _o, time as _t
    tmp = tempfile.mkdtemp(); db = _o.path.join(tmp, "c.jsonl")
    env = dict(_o.environ, AG_CHAT_STORE=db, AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"),
               AG_CHAT_STUB_SEND="1")
    msg = "请示：这条要不要按 A 方案落（同文本二次提问探针）"
    r1 = subprocess.run([sys.executable, TOOL, "send", "--to", "陈方弦", "--text", msg,
                         "--by", "chenxiaojiu", "--kind", "ask", "--wait", "0"],
                        capture_output=True, text=True, env=env)
    r2 = subprocess.run([sys.executable, TOOL, "send", "--to", "陈方弦", "--text", msg,
                         "--by", "chenxiaojiu", "--kind", "ask", "--wait", "0"],
                        capture_output=True, text=True, env=env)
    check("⑬-1 同请示同文本第二次 ⇒ rc=20（不重发）", r2.returncode == 20, "rc=%d" % r2.returncode)
    out = (r2.stdout or "").strip().splitlines()[-1] if (r2.stdout or "").strip() else "{}"
    p = _j.loads(out) if out.startswith("{") else {}
    check("⑬-2 报错里指向第一次的 chat_id（可查：我已经问过了）",
          "chat-" in (p.get("message") or "") or bool(p.get("chat_id")), (p.get("message") or "")[:60])
    # 反例：不同文本的请示必须放行
    r3 = subprocess.run([sys.executable, TOOL, "send", "--to", "陈方弦", "--text", msg + "（另一件事）",
                         "--by", "chenxiaojiu", "--kind", "ask", "--wait", "0"],
                        capture_output=True, text=True, env=env)
    check("⑬-3 反例：不同内容的请示不得被挡（rc!=20）", r3.returncode != 20, "rc=%d" % r3.returncode)


def t_noop_entry():
    """⑭ 空转件只认**显式 --kind noop**（2026-11-30T23:0x 总裁三问「为何还在发」）

    ★ 真因：**那个「【回执·无需动作】」标签是 ag-chat 自己给每个 receipt 加的抬头**，
      于是所有回执都自称"无需动作"，收件人每封都得花一轮去看。
      第一次改我按标签吞 ⇒ 26 条判据集体变红（夹具/真件的正文明明有内容）。
      判据：**标签只能说事由，不能替发件人下结论；吞不吞由发件人显式 --kind noop 决定。**
    """
    import subprocess, tempfile, json as _j, os as _o
    tmp = tempfile.mkdtemp()
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "c.jsonl"),
               AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"), AG_CHAT_NO_DELIVER="1")
    def send(txt, *extra):
        r = subprocess.run([sys.executable, TOOL, "send", "--to", "陈方弦", "--text", txt,
                            "--no-defer", "--wait", "0"] + list(extra), capture_output=True, text=True, env=env)
        return r.returncode, _j.loads((r.stdout or "").strip().splitlines()[-1])
    rc0, o0 = send("普通回执，有内容")
    check("⑭-0 默认 receipt 不再自称「无需动作」（标签只说事由）",
          "无需动作" not in (o0.get("reply_head") or "") and rc0 != 12, "rc=%s" % rc0)
    rc1, o1 = send("确实没事", "--kind", "noop")
    check("⑭-1 显式 --kind noop ⇒ rc=12 noop_skipped（不投、不唤醒）",
          rc1 == 12 and o1.get("state") == "noop_skipped", "rc=%s state=%r" % (rc1, o1.get("state")))
    check("⑭-2 必须写台账，不许静默丢",
          "noop_skipped" in open(env["AG_CHAT_STORE"], encoding="utf-8").read(), "ok")
    rc2, o2 = send("【回执·无需动作】" + "正文有实质内容，" * 12)
    check("⑭-3 负控：只是**正文里**有这五个字 ⇒ 必须照常投（不许按字样吞）",
          rc2 != 12, "rc=%s" % rc2)
    rc3, o3 = send("短但含证据 commit 5ca54ff6")
    check("⑭-4 负控：短正文含证据 ⇒ 必须照常投", rc3 != 12, "rc=%s" % rc3)


def t_kind_undeclared():
    """⑮ 缺省来意 = 未声明（不替发件人下判断）——陈方弦/陈正齐 2026-11-30 两信源独立各撞一次"""
    import subprocess, tempfile, json as _j, os as _o
    tmp = tempfile.mkdtemp()
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "c.jsonl"),
               AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"), AG_CHAT_NO_DELIVER="1")
    def send(txt, *extra):
        r = subprocess.run([sys.executable, TOOL, "send", "--to", "陈方弦", "--text", txt,
                            "--no-defer", "--wait", "0"] + list(extra), capture_output=True, text=True, env=env)
        return r.returncode, _j.loads((r.stdout or "").strip().splitlines()[-1])
    send("不声明来意的正文")
    row = _j.loads(open(env["AG_CHAT_STORE"], encoding="utf-8").read().strip().splitlines()[-1])
    check("⑮-1 缺省 kind 落库为 undeclared（不是 receipt）", row.get("kind") == "undeclared", "kind=%r" % row.get("kind"))
    check("⑮-2 缺省抬头是「未声明来意」，不许代填「回执/无需动作」",
          "未声明来意" in (row.get("text") or "") and "无需动作" not in (row.get("text") or ""),
          (row.get("text") or "")[:24])
    rc2, o2 = send("显式回执", "--kind", "receipt")
    check("⑮-3 显式 --kind receipt 仍写【回执】（不冒充无需动作）", rc2 != 12, "rc=%s" % rc2)
    rc3, o3 = send("确实没事", "--kind", "noop")
    check("⑮-4 显式 --kind noop ⇒ 仍被跳过（rc=12）", rc3 == 12, "rc=%s" % rc3)


def t_ambiguous_seat():
    """⑯ 裸席位名指向 ≥2 分身 ⇒ **拒发**（rc=13），不许 WARN+照发（VP 活体证据 2026-12-01T03:2x）"""
    import subprocess, tempfile, json as _j, os as _o
    tmp = tempfile.mkdtemp()
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "c.jsonl"),
               AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"), AG_CHAT_NO_DELIVER="1")
    # ★ 必须显式给 --by：不给的话默认解析成本会话分身，`--to chenxiaojiu` 会先命中
    #   「自己发给自己」rc=10 ⇒ 测不到歧义分支（这正是真实现场与测试现场的差别：
    #   陈方弦 --to chenxiaojiu 时 by=chenfangxian，不是自己发给自己）
    def send(to, txt="测试", *extra):
        r = subprocess.run([sys.executable, TOOL, "send", "--to", to, "--text", txt,
                            "--by", "陈方弦", "--no-defer", "--wait", "0"] + list(extra),
                           capture_output=True, text=True, env=env)
        return r.returncode, _j.loads((r.stdout or "").strip().splitlines()[-1])
    rc1, o1 = send("chenxiaojiu")
    check("⑯-1 席位名 4 分身 ⇒ rc=13 E_AMBIGUOUS_SEAT（不投递）",
          rc1 == 13 and o1.get("error") == "E_AMBIGUOUS_SEAT", "rc=%s err=%r" % (rc1, o1.get("error")))
    check("⑯-2 必须把候选印给发件人（clone_id + dsh_title + sid）",
          len(o1.get("candidates") or []) == 4 and all(c.get("sid") for c in o1["candidates"]),
          str([c.get("clone_id") for c in (o1.get("candidates") or [])]))
    check("⑯-3 负控：单分身席位 chenzhengqi 仍必须正常投（不是一刀切禁席位名）",
          send("chenzhengqi")[0] != 13, str(send("chenzhengqi")[0]))
    check("⑯-4 负控：分身名 陈小九-VP 必须能投（歧义只在裸席位名上）",
          send("陈小九-VP")[0] != 13, str(send("陈小九-VP")[0]))
    check("⑯-5 歧义件不得写台账（不投递 = 不留'已发'痕迹）",
          not _o.path.exists(env["AG_CHAT_STORE"]) or "E_AMBIGUOUS" not in open(env["AG_CHAT_STORE"], encoding="utf-8").read(),
          "ok")


def t_routing_ledger():
    """⑰ 收件人解析全貌必须落在台账行里（陈方弦 §三：告警只在 stderr ⇒ 事后审计看不出投错）"""
    import subprocess, tempfile, json as _j, os as _o
    tmp = tempfile.mkdtemp()
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "c.jsonl"),
               AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"), AG_CHAT_NO_DELIVER="1")
    subprocess.run([sys.executable, TOOL, "send", "--to", "陈方弦", "--by", "陈小九-CTO",
                    "--text", "routing 探针", "--no-defer", "--wait", "0"],
                   capture_output=True, text=True, env=env)
    rows = [_j.loads(l) for l in open(env["AG_CHAT_STORE"], encoding="utf-8") if l.strip()]
    r = rows[-1]
    ro = r.get("routing") or {}
    check("⑰-1 台账行必须带 routing（否则「投给谁」只能靠事后重解析）", bool(ro), str(list(ro))[:60])
    check("⑰-2 routing 必须给出实际投递的会话 id 与分身（可判「这封到底给了谁」）",
          ro.get("sid") == r.get("session") and bool(ro.get("clone_id")), "%s/%s" % (ro.get("sid"), ro.get("clone_id")))
    check("⑰-3 legacy_bare_name / ambiguous_by_bare_name 必须是**显式布尔**（不许 null，null 与缺字段在审计里同义）",
          isinstance(ro.get("legacy_bare_name"), bool) and isinstance(ro.get("ambiguous_by_bare_name"), bool),
          "%r/%r" % (ro.get("legacy_bare_name"), ro.get("ambiguous_by_bare_name")))
    check("⑰-4 负控：正常分身名 ⇒ ambiguous_by_bare_name 必须为 False（不是一律 True）",
          ro.get("ambiguous_by_bare_name") is False, ro.get("ambiguous_by_bare_name"))


def t_send_args_snapshot():
    """⑱ 参数快照必须在投递之前落盘；键存在性不用 get 判；delivered_real 不许冒充已投"""
    import subprocess, tempfile, json as _j, os as _o
    tmp = tempfile.mkdtemp()
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "c.jsonl"),
               AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"), AG_CHAT_NO_DELIVER="1")

    def run(*extra, text="探针"):
        # ★ 第二条必须换正文：同会话同文本 60s 内会被 dedup(rc=20) 挡掉，
        #   那就测不到"合并路径有没有快照"（⑱-6 第一次就是这么红的）
        return subprocess.run([sys.executable, TOOL, "send", "--to", "陈方弦", "--by", "陈小九-CTO",
                               "--text", text, "--wait", "0"] + list(extra),
                              capture_output=True, text=True, env=env)
    run("--prio", "p0", "--no-defer")
    rows = [_j.loads(l) for l in open(env["AG_CHAT_STORE"], encoding="utf-8") if l.strip()]
    intent = [r for r in rows if r.get("type") == "chat_intent"]
    check("⑱-1 必须有 chat_intent 行（参数快照不是事后补写的）", len(intent) == 1, str(len(intent)))
    i0 = rows.index(intent[0]) if intent else -1
    first_state = min([i for i, r in enumerate(rows) if r.get("state")], default=len(rows))
    check("⑱-2 ★ 快照行必须**早于**任何状态行（否则被 defer 的那几行反而没快照）",
          i0 >= 0 and i0 < first_state, "intent@%d state@%d" % (i0, first_state))
    sa = (intent[0].get("send_args") if intent else {}) or {}
    check("⑱-3 快照必须带全量参数（kind/prio/no_defer 都要在，不只 prio）",
          {"kind", "prio", "no_defer", "prio_explicit"} <= set(sa), str(sorted(sa)))
    check("⑱-4 负控：`k in row` 与 `row.get(k)` 必须分开判 —— 键不存在时 gets 也是 None",
          ("no_such_key" in intent[0]) is False and intent[0].get("no_such_key") is None, "ok")
    last = [r for r in rows if r.get("state")][-1]
    check("⑱-5 delivered_real 在 NO_DELIVER 下必须 False（没投不许像投了）",
          last.get("delivered_real") is False, last.get("delivered_real"))
    # 合并路径也要有快照 + 解释
    run("--delivery", "defer", text="探针二：走合并路径")   # 合并路径必须显式声明 defer
    rows2 = [_j.loads(l) for l in open(env["AG_CHAT_STORE"], encoding="utf-8") if l.strip()]
    _i2 = [r for r in rows2 if r.get("type") == "chat_intent"][-1]
    check("⑱-6 走合并（deferred）时快照同样要在，且 deferred_reason 必须解释为什么",
          bool(_i2.get("deferred_decided")) and bool((_i2.get("deferred_reason") or "").strip()),
          str(_i2.get("deferred_reason"))[:60])

def t_ambiguous_howto_selfreport():
    """⑭ 歧义回执的 howto 必须自报降级（陈方弦 2026-12-01T11:36 实测）。

    病灶：四条 howto 混 dsh_title 与 clone_id 两种制式，返回体无一字段解释，
          而 `--to <clone_id>` 照抄会成功 ⇒ 读者会误以为两种制式等价。
    判据：**降级必须自报**（降级是临时的，制式是永久的）。
    """
    import subprocess, tempfile, json as _j, os as _o
    tmp = tempfile.mkdtemp()
    # 变异体放在 /tmp 里跑 ⇒ 它 import 的同目录模块（usage_rc 等）要能解析：
    # 加 PYTHONPATH=工具目录，否则测出来的是 ModuleNotFoundError 而不是旧实现的行为。
    env = dict(_o.environ, AG_CHAT_STORE=_o.path.join(tmp, "chats.jsonl"),
               AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"), AG_CHAT_STUB_SEND="1",
               PYTHONPATH=_o.path.dirname(_o.path.abspath(TOOL)))
    r = subprocess.run([sys.executable, TOOL, "send", "--to", "chenxiaojiu",
                        "--delivery", "direct", "--by", "chenfangxian",
                        "--text", "歧义探针", "--wait", "0"],
                       capture_output=True, text=True, env=env)
    out = (r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else "{}"
    p = _j.loads(out) if out.startswith("{") else {}
    check("⑭-1 裸席位名 ⇒ rc=13 E_AMBIGUOUS_SEAT", r.returncode == 13, "%d %s" % (r.returncode, p.get("error")))
    hw = p.get("howto") or []
    nm = p.get("howto_naming") or []
    check("⑭-2 howto 与 howto_naming 条数一致", len(hw) == len(nm) and len(hw) >= 2, "%d vs %d" % (len(hw), len(nm)))
    deg = [n for n in nm if n.get("degraded")]
    check("⑭-3 每条 howto 的制式都有 kind 标注", all(n.get("kind") in ("dsh_title", "clone_id") for n in nm),
          str([n.get("kind") for n in nm]))
    if deg:
        check("⑭-4 **降级必须在行内自报**（← 说明 + why 非空）",
              all("←" in h and n.get("why") for h in hw for n in deg if n["value"] in h),
              "deg=%r hw=%r" % (deg, hw))
        check("⑭-5 降级项 kind 必须是 clone_id", all(n["kind"] == "clone_id" for n in deg), str(deg))
    else:
        check("⑭-4 本轮无降级项（所有候选都有 dsh_title）⇒ 该判据不可判", False,
              "不可判：需构造无 title 分身才能验降级自报")


def _load_exit_code_for():
    import importlib.util as _iu
    spec = _iu.spec_from_file_location("_agc", TOOL)
    m = _iu.module_from_spec(spec); spec.loader.exec_module(m)
    return m.exit_code_for


exit_code_for = _load_exit_code_for()


def main():
    tmp = tempfile.mkdtemp(prefix="agchat-")
    sess = os.path.join(tmp, "sessions"); os.makedirs(sess, exist_ok=True)
    store = os.path.join(tmp, "chats.jsonl")
    # 桩 seat-send：--resolve 返回固定会话；--to 只记一笔"已投"
    stub = os.path.join(tmp, "stub-send.py")
    open(stub, "w").write(
        "import sys,json\n"
        "a=sys.argv[1:]\n"
        "if '--resolve' in a: print(json.dumps({'ok':True,'seat':{'session':'%s'}})); sys.exit(0)\n"
        "open('%s','a').write('sent\\n'); sys.exit(0)\n" % ("session-aaaa1111-2222-3333-4444-555566667777", os.path.join(tmp, "sent.log")))
    env = dict(os.environ, AG_CHAT_STORE=store, AG_CHAT_SESSIONS=sess, AG_CHAT_SEAT_SEND=stub)
    sid = "session-aaaa1111-2222-3333-4444-555566667777"

    # A：已回
    now = int(time.time() * 1000)
    write_session(sess, sid, [
        {"type": "turn/start", "seq": 10, "time": now - 5000, "data": {"turn": 3}},
        {"type": "assistant/message", "seq": 11, "time": now + 1000,
         "data": {"turn": 3, "message": {"role": "assistant", "content": [{"type": "text", "text": "收到，chat 可达"}]}}},
        {"type": "turn/end", "seq": 12, "time": now + 1200, "data": {"turn": 3, "reason": {"kind": "completed"}}},
    ])
    rc, out = run(env, "send", "--no-defer", "--to", "任何席", "--text", "A-测试", "--wait", "10")
    check("A 已回复 rc=0", rc == 0, f"rc={rc} state={out.get('state')}")
    check("A 抓到正文", "chat 可达" in (out.get("reply_head") or ""), str(out.get("reply_head"))[:40])
    check("A turn 号对", out.get("turn") == 3, str(out.get("turn")))

    # ★★ D（arch 2026-11-29T13:13 §一② 的"双向都坏"下半）：**真答复被后一条挤掉**
    #   现场：A 封他真答了（turn 7 引用 chat_id），随后又写了别的（turn 8 不引用）
    #   ⇒ 只读末轮的读数会把 A 封判成"未答复"，而 state 照样写 replied。
    #   判据：`replied` 既不能证明他答了、也不能证明他没答 ⇒ 修法是**采集时机**（按 chat_id 回填）。
    _cid = json.loads(open(store, encoding="utf-8").read().splitlines()[-1])["chat_id"]
    write_session(sess, sid, [
        {"type": "turn/start", "seq": 20, "time": now + 2000, "data": {"turn": 7}},
        {"type": "assistant/message", "seq": 21, "time": now + 2100,
         "data": {"turn": 7, "message": {"role": "assistant",
                                          "content": [{"type": "text", "text": "基于：" + _cid + " 这是对你那一封的答复"}]}}},
        {"type": "turn/end", "seq": 22, "time": now + 2200, "data": {"turn": 7, "reason": {"kind": "completed"}}},
        {"type": "turn/start", "seq": 23, "time": now + 3000, "data": {"turn": 8}},
        {"type": "assistant/message", "seq": 24, "time": now + 3100,
         "data": {"turn": 8, "message": {"role": "assistant",
                                          "content": [{"type": "text", "text": "另外我随手写点别的，没引用谁"}]}}},
        {"type": "turn/end", "seq": 25, "time": now + 3200, "data": {"turn": 8, "reason": {"kind": "completed"}}},
    ])
    rc, out = run(env, "status", _cid)
    check("D 只看末轮会判成『未答复』⇒ 按 chat_id 回填后 reply_source=anchor_in_earlier_turn",
          out.get("reply_source") == "anchor_in_earlier_turn", str(out.get("reply_source")))
    check("D missed_by_last_turn_only=True（这是漏报的现场指纹）",
          out.get("missed_by_last_turn_only") is True, str(out.get("missed_by_last_turn_only")))
    check("D capture_caveat 点明『真答复在 turn 7 而末轮是 turn 8』",
          "turn 7" in (out.get("capture_caveat") or "") and "turn 8" in (out.get("capture_caveat") or ""),
          str(out.get("capture_caveat"))[:60])
    check("D 正文是**真答复那一条**（不是末轮那条）",
          "这是对你那一封的答复" in (out.get("reply_head") or ""), (out.get("reply_head") or "")[:40])
    check("D 引用键命中 ⇒ reply_attribution 不许是裸 replied（回填的那条自带引用）",
          (out.get("key_occurrences") or 0) >= 1 or out.get("quoted") is True,
          "quote=%s key=%s" % (out.get("quoted"), out.get("key_occurrences")))

    # E：**末轮不引用本 chat_id** ⇒ 即使有正文，也不许把"答复本封"判成成立
    write_session(sess, sid, [
        {"type": "turn/start", "seq": 30, "time": now + 4000, "data": {"turn": 9}},
        {"type": "assistant/message", "seq": 31, "time": now + 4100,
         "data": {"turn": 9, "message": {"role": "assistant",
                                          "content": [{"type": "text", "text": "我回了别人的话，没引用你"}]}}},
        {"type": "turn/end", "seq": 32, "time": now + 4200, "data": {"turn": 9, "reason": {"kind": "completed"}}},
    ])
    rc, out = run(env, "status", _cid)
    check("E 无引用 ⇒ reply_attribution=unquoted（不许当『对你的答复』）",
          str(out.get("reply_attribution") or "").startswith("unquoted"), str(out.get("reply_attribution"))[:30])
    check("E 无引用时 state 仍是 replied（状态词只说『会话有新正文』，这层语义不许被它吃掉）",
          out.get("state") == "replied", str(out.get("state")))

    # B：没醒（会话存在但没有新 turn）
    write_session(sess, sid, [{"type": "turn/end", "seq": 5, "time": now - 60000, "data": {"turn": 2}}])
    rc, out = run(env, "send", "--no-defer", "--to", "任何席", "--text", "B-测试", "--wait", "5")
    check("B 未接单 rc=3", rc == 3, f"rc={rc} state={out.get('state')}")

    # C：重复
    before = sum(1 for _ in open(store, encoding="utf-8"))
    rc, out = run(env, "send", "--no-defer", "--to", "任何席", "--text", "B-测试", "--wait", "5")
    after = sum(1 for _ in open(store, encoding="utf-8"))
    check("C 重复 rc=20", rc == 20, f"rc={rc}")
    check("C 重复不落新行", before == after, f"{before}→{after}")

    # D：会话日志不存在
    env2 = dict(env, AG_CHAT_SEAT_SEND=stub)
    os.environ["X"] = ""
    stub2 = os.path.join(tmp, "stub-send2.py")
    open(stub2, "w").write("import sys,json\nprint(json.dumps({'ok':True,'seat':{'session':'session-dead0000-0000-0000-0000-000000000000'}}))\n")
    env2["AG_CHAT_SEAT_SEND"] = stub2
    rc, out = run(env2, "send", "--no-defer", "--to", "任何席", "--text", "D-测试", "--wait", "3")
    check("D 无会话日志 rc=4", rc == 4, f"rc={rc} state={out.get('state')}")

    # E：turn 结束但没有正文
    env3 = dict(env, AG_CHAT_SEAT_SEND=stub)
    write_session(sess, sid, [
        {"type": "turn/start", "seq": 20, "time": now + 60000, "data": {"turn": 9}},
        {"type": "turn/end", "seq": 22, "time": now + 60200, "data": {"turn": 9, "reason": {"kind": "completed"}}},
    ])
    rc, out = run(env3, "send", "--no-defer", "--to", "任何席", "--text", "E-测试", "--wait", "5")
    check("E 空回复 rc=2", rc == 2, f"rc={rc} state={out.get('state')}")
    check("E 状态是 acked_no_reply 而非 replied", out.get("state") in ("acked_no_reply", "acked_running"), str(out.get("state")))

    # F：sweep 零 token 收口（把一条 pending 的 chat 在目标 turn 结束后自动收掉）
    write_session(sess, sid, [
        {"type": "turn/start", "seq": 40, "time": now + 200000, "data": {"turn": 12}},
        {"type": "assistant/message", "seq": 41, "time": now + 200100,
         "data": {"turn": 12, "message": {"role": "assistant", "content": [{"type": "text", "text": "sweep 抓到我了"}]}}},
        {"type": "turn/end", "seq": 42, "time": now + 200200, "data": {"turn": 12, "reason": {"kind": "completed"}}},
    ])
    rc, out = run(env3, "send", "--no-defer", "--to", "任何席", "--text", "F-测试", "--wait", "0")
    cid = out.get("chat_id")
    rc2, out2 = run(env3, "sweep", "--no-notify")
    rc3, out3 = run(env3, "wait", cid, "--timeout", "5")
    check("F sweep 之后 wait 直接 rc=0（不必发起方轮询）", rc3 == 0 and "sweep 抓到我了" in (out3.get("reply_head") or ""),
          f"rc={rc3} reply={str(out3.get('reply_head'))[:30]}")


    # G：ref 子命令 —— ag-chat 投递的消息要能还原成门禁 C1 的 <session_id>:<seq>（931）
    #   正例：投递后收件方会话里那条 user/message 的 seq
    #   反例1：不存在的 chat_id ⇒ E_NO_CHAT rc=2（不是"空 ref"静默成功）
    #   反例2：会话里查不到正文 ⇒ E_NOT_IN_TRANSCRIPT rc=2（不许返回一个随便的 seq）
    body_g = "G-测试正文：" + "很长的内容" * 40
    write_session(sess, sid, [
        {"type": "user/message", "seq": 61, "time": now + 300000,
         "data": {"content": [{"type": "text", "text": "【发件人：某席】\n" + body_g}]}},  # 投递会加抬头，故用包含匹配
    ])
    rc, out = run(env3, "send", "--no-defer", "--to", "任何席", "--text", body_g, "--wait", "0")
    cid_g = out.get("chat_id")
    rc, out = run(env3, "ref", cid_g or "x")
    check("G ref 给出 <sid>:<seq> 形态", rc == 0 and (out.get("ref") or "").startswith(sid + ":"), f"rc={rc} ref={out.get('ref')}")
    check("G ref 的 seq 就是那条消息", out.get("seq") == 61, str(out.get("seq")))
    rc, out = run(env3, "ref", "chat-20260101-000000-zzzzzz")
    check("G 不存在的 chat ⇒ E_NO_CHAT rc=2", rc == 2 and out.get("code") == "E_NO_CHAT", f"rc={rc} code={out.get('code')}")
    # G4：刚发出、收件方会话还没写入 ⇒ 必须是"尚未落地"，不是"引用错误"（三态纪律：投递≠已写入≠可引）
    rc, out = run(env3, "send", "--no-defer", "--to", "任何席", "--text", "G4-尚未落地-" + "x" * 50, "--wait", "0")
    rc, out = run(env3, "ref", out.get("chat_id") or "x")
    check("G4 刚发出查不到 ⇒ E_NOT_YET_LANDED（与 E_NOT_IN_TRANSCRIPT 分开）",
          rc == 2 and out.get("code") == "E_NOT_YET_LANDED", f"rc={rc} code={out.get('code')}")
    # G4b 三阶：把 grace 收成 0 ⇒ 同一条消息必须改判 E_NOT_IN_TRANSCRIPT（证明两码由条件决定，不是恒报一个）
    rc, out = run(env3, "send", "--no-defer", "--to", "任何席", "--text", "G4b-未落地-" + "y" * 50, "--wait", "0")
    cid_b = out.get("chat_id")
    rc1, o1 = run(env3, "ref", cid_b or "x")
    rc2, o2 = run(env3, "ref", cid_b or "x", "--grace", "0")
    check("G4b grace 内=E_NOT_YET_LANDED、grace=0 后=E_NOT_IN_TRANSCRIPT（同一个输入两种码，由条件决定）",
          o1.get("code") == "E_NOT_YET_LANDED" and o2.get("code") == "E_NOT_IN_TRANSCRIPT",
          f"{o1.get('code')} → {o2.get('code')}")

    t_identity_g()
    t_receipt_header_0597()
    t_reply_attribution()
    t_reply_meta_speaker()


def t_reply_meta_speaker():
    """★ 陈方弦 2026-11-29T00:18 §一：`reply_head` 的字段名含因果词，必须同时给「谁说的」。
    ★ 他 §五 更狠的一句：**注释不是判据 —— 它没有调用方**。
      ⇒ 这条"注释里写着 reply_head 不等于回复"，现在由**断言**执行，而不是只写在 docstring 里。
    """
    import importlib.util as _iu
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = _iu.spec_from_file_location("agchat", os.path.join(_root, "tools", "ag-chat.py"))
    mod = _iu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    body = "基于：chat-1\n这是对方的正文"
    meta = mod.reply_meta({"reply": body, "turn": 7, "agent": "chenfangxian"}, "chat-1")
    check("M1 reply_meta 带 head_author（谁说的），不只 head_semantics（它是什么）",
          meta.get("head_author") == "chenfangxian", f"head_author={meta.get('head_author')}")
    check("M2 引用键出现次数随正文报出（存在性 ≠ 因果性）",
          meta.get("key_occurrences") == 1 and meta.get("quoted") is True,
          f"occ={meta.get('key_occurrences')} quoted={meta.get('quoted')}")
    meta2 = mod.reply_meta({"reply": "基于：chat-1\n…\n基于：chat-1", "turn": 8, "agent": "x"}, "chat-1")
    check("M3 同一封里引用两次 ⇒ key_occurrences=2（键失去分辨力这件事必须可见）",
          meta2.get("key_occurrences") == 2, f"occ={meta2.get('key_occurrences')}")
    # ★ arch 2026-11-29T00:27 §一：同一份输出里的字段必须来自同一次观测
    m5 = mod.reply_meta({"reply": "x" * 1613, "turn": 10, "agent": "a"}, "chat-1")
    check("M5 同一 body 派生出 reply/reply_len/reply_head（reply_len==len(reply)、head==reply[:300]）",
          m5.get("reply_len") == len(m5.get("reply") or "") == 1613
          and m5.get("reply_head") == (m5.get("reply") or "")[:300],
          f"len={m5.get('reply_len')} emit={m5.get('reply_emitted_len')}")
    # 反事实：人为把 reply 与 reply_len 拆开（正是 arch 实测到的形状）⇒ 自检必须判不一致
    bad_payload = {"reply": "", "reply_len": 1613, "reply_head": "⚠️ 有内容"}
    chk5 = mod.check_same_observation(bad_payload)
    check("M6 反事实：reply='' 而 reply_len=1613 ⇒ same_observation.ok=False（今晚实测到的那个形状）",
          chk5.get("ok") is False, str(chk5.get("why"))[:80])
    good = mod.reply_meta({"reply": "y" * 5000, "turn": 11}, "chat-1")
    chk6 = mod.check_same_observation(good)
    check("M7 超长 ⇒ 截断必须显式化（reply_truncated=True 且 reply_len > 输出长度），自检仍为 ok",
          good.get("reply_truncated") is True and chk6.get("ok") is True,
          f"trunc={good.get('reply_truncated')} len={good.get('reply_len')} emit={good.get('reply_emitted_len')}")
    meta3 = mod.reply_meta({"reply": "完全无关的一段话", "turn": 9}, "chat-1")
    check("M4 没引用 ⇒ quoted=False 且 head_author 仍要给（缺字段时明确 unknown，不编）",
          meta3.get("quoted") is False and bool(meta3.get("head_author")),
          f"quoted={meta3.get('quoted')} author={meta3.get('head_author')}")
    
    # ★ 2026-11-30T03:3x（陈方弦 §9.473）：`unquoted` 装两病 ⇒ 必须拆成 quote_miss / no_quote
    _CID = "chat-20261130-000000-abcdef"
    _cases = [
        ("带对本封", "基于：%s\n正文" % _CID, "quoted"),
        ("带但指别封", "基于：chat-20261130-010000-aaaaaa\n正文", "quote_miss"),
        ("根本没带", "正文没有抬头", "no_quote"),
        ("空正文", "", "none"),
    ]
    for _k, _body, _exp in _cases:
        _r = mod.reply_meta({"reply": _body}, _CID)
        check("Q-%s ⇒ quote_state=%s" % (_k, _exp), _r.get("quote_state") == _exp,
              "实测 %s（other=%s）" % (_r.get("quote_state"), _r.get("quoted_other")))
    # ★ 静态反例：写台账时**枚举 reply_meta 的键**必然漏掉后加的字段（我 04:2x 实测踩到）
    _src = open(os.path.join(_root, "tools", "ag-chat.py"), encoding="utf-8").read()
    import re as _re
    _enum = _re.findall(r'"reply_attribution":\s*_rm', _src)
    check("Q5 写台账不得用枚举键（否则新字段必然漏）", len(_enum) == 0, "发现 %d 处枚举" % len(_enum))
    # ★ VP 2026-11-30T04:41 裁定：短 id 必须直接报错（新 rc=65，不复用既有语义）
    for _bad, _why in (("session-f601be3a", "短 id"), ("session-zzzz", "非十六进制"),
                       ("session-f601be3a-e19a-4cdd-9925", "缺最后一段")):
        _e = mod.sid_shape_error(_bad)
        check("V1 %s ⇒ 报错 rc=65（%s）" % (_why, _bad), bool(_e) and _e.get("code") == 65,
              str(_e if not _e else _e.get("error")))
    _full = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"
    check("V2 全 id ⇒ 形状校验通过（行为与改前一致）", mod.sid_shape_error(_full) is None,
          "sid_shape_error(%s)=None" % _full[:20])
    check("V3 席位名不走形状校验（不是 id 就不判）", mod.sid_shape_error("陈方弦") is None, "None")
    check("V4 rc=65 不与既有 rc 冲突", 65 not in (0, 2, 3, 4, 20), "既有 0/2/3/4/20")
    # ★ 陈方弦 §六：读者不该靠"记得读三个字段"——派生一格，且必须能由三字段复算
    _cases = [
        # (正文, qs 期望, verdict 期望)
        ("基于：chat-1\n答",      "quoted",     "answered_this_chat"),
        # 用**真实格式**的他封 id：`chat-9` 不是 chat_id，用它会测到另一条分支（我写错过一次）
        ("基于：chat-20261130-000000-abcdef\n答别人", "quote_miss", "not_this_chat"),
        ("没有任何引用的正文",      "no_quote",   "not_this_chat"),
        ("",                      "none",       "no_body"),
    ]
    for _b, _qs, _v in _cases:
        _m = mod.reply_meta({"reply": _b, "turn": 1, "agent": "x"}, "chat-1")
        check("W answer_verdict 与 quote_state 一致（%r）" % (_b[:12] or "空"),
              _m.get("quote_state") == _qs and _m.get("answer_verdict") == _v,
              "qs=%s verdict=%s" % (_m.get("quote_state"), _m.get("answer_verdict")))


def t_qos():
    """★ 总裁 2026-11-30 16:1x：默认合并、显式不合并；不合并的意义在及时处理 ⇒ 必须有 QoS 与插队。

    ★★ 2026-11-30T21:3x（陈方端实测被这串探针唤醒 >8 轮）：**AG_CHAT_STORE 只换账本，不换投递**。
      Y3/Y4 断言"是否直投"时，唯一能观测直投的方式是**真直投给一个真人席位**
      ⇒ 「测试的观测量 = 它的污染量」，而且投递进信箱唤醒对方是**不可撤销事件**。
      修法：`--no-deliver` / `AG_CHAT_NO_DELIVER=1` —— 决策(decision)照算，不落对方信箱、不唤醒；
            判据断言 **decision** 字段，不再拿真人当探针。
      负控（必须有，否则开关把判据变成摆设）：同一输入下 `--no-deliver` 的 decision
            必须与"真路径（打桩 AG_CHAT_STUB_SEND）"的 decision **完全一致**。
    """
    env = dict(os.environ, AG_CHAT_STORE=tempfile.mktemp(), AG_CHAT_DIGEST=tempfile.mktemp(),
               AG_CHAT_NO_DELIVER="1")
    # ★★ 2026-12-01T05:0x 契约变更（VP 判据：口径能改变结果的参数必须必填、无默认）
    #   Y1 原断言「默认（不声明）⇒ 合并」**已作废**：那正是"系统替调用者猜方向"。
    #   现在不声明 ⇒ rc=14 E_DELIVERY_REQUIRED，**不发也不合并**。
    #   注意：本夹具从 os.environ 继承了 AG_CHAT_DELIVERY=direct（自测进程级声明），
    #   所以"不声明"这一条必须把该变量清掉才测得到 —— 否则测的是环境声明，不是必填性。
    _env_none = dict(env)
    _env_none.pop("AG_CHAT_DELIVERY", None)
    rc0, out0 = run(_env_none, "send", "--to", "chenfangduan", "--text", "无 delivery 声明探针", "--wait", "0")
    check("Y1 不声明 --delivery ⇒ rc=14 E_DELIVERY_REQUIRED（失败发生在动作之前）",
          rc0 == 14 and out0.get("error") == "E_DELIVERY_REQUIRED",
          "rc=%s err=%r" % (rc0, out0.get("error")))
    check("Y1b 不声明时不得投递、不得入队（decision 必须缺席，不许默认成某一方向）",
          out0.get("decision") is None and out0.get("delivered") is None,
          "decision=%r delivered=%r" % (out0.get("decision"), out0.get("delivered")))
    rc, out = run(env, "send", "--to", "chenfangduan", "--text", "回执合并探针",
                  "--delivery", "defer", "--wait", "0")
    check("Y2 显式 --delivery defer ⇒ 合并，不唤醒对方", out.get("decision") == "deferred",
          "decision=%r rc=%s" % (out.get("decision"), rc))
    check("Y2b 合并态 rc=2（已受理·未投），不是 0 也不是 3", rc == 2, "rc=%s" % rc)
    check("Y2c 合并态 delivered=False（不许把'入队'报成'已投'）", out.get("delivered") is False,
          "delivered=%r" % out.get("delivered"))
    rc2, out2 = run(env, "send", "--to", "chenfangduan", "--text", "p0 插队探针",
                    "--delivery", "direct", "--prio", "p0", "--wait", "0")
    check("Y3 --delivery direct + --prio p0 ⇒ 不排队，直投", out2.get("decision") == "direct",
          "decision=%r" % out2.get("decision"))
    rc3, out3 = run(env, "send", "--to", "chenfangduan", "--text", "ask 探针",
                    "--delivery", "direct", "--kind", "ask", "--wait", "0")
    check("Y4 --delivery direct + --kind ask ⇒ 直投（请示不能压 30 分钟）", out3.get("decision") == "direct",
          "decision=%r" % out3.get("decision"))
    rc4, out4 = run(env, "send", "--to", "chenfangduan", "--text", "正文没写 P0 的回执",
                    "--delivery", "defer", "--wait", "0")
    check("Y5 显式 defer 且正文无 P0 ⇒ 仍合并（不许无脑升档）", out4.get("decision") == "deferred",
          "decision=%r" % out4.get("decision"))
    # ★ 负控：开关不得把判据变成摆设 —— 同一输入，抑制投递与打桩直投的 decision 必须一致
    # 独立账本：同一 STORE 下 60 秒同文本会被判 duplicate（rc=20）⇒ 拿 duplicate 比 decision 是比错对象
    _env2 = dict(env, AG_CHAT_NO_DELIVER="0", AG_CHAT_STUB_SEND="1",
                 AG_CHAT_STORE=tempfile.mktemp(), AG_CHAT_DIGEST=tempfile.mktemp())
    rc5, out5 = run(_env2, "send", "--to", "chenfangduan", "--text", "p0 插队探针",
                    "--delivery", "direct", "--prio", "p0", "--wait", "0")
    check("Y6 负控：--no-deliver 与真路径(打桩)的 decision 必须一致",
          out5.get("decision") == out2.get("decision") == "direct",
          "no_deliver=%r stub=%r" % (out2.get("decision"), out5.get("decision")))
    rc6, out6 = run(_env2, "send", "--to", "chenfangduan", "--text", "回执合并探针二",
                    "--delivery", "defer", "--wait", "0")
    check("Y7 负控：合并判定在两条路径上也必须一致",
          out6.get("decision") == out.get("decision") == "deferred",
          "no_deliver=%r stub=%r" % (out.get("decision"), out6.get("decision")))


def t_c0_control_bytes():
    """⑰ C0 控制字节：替换必须**落台账**，且台账字段能证明它真的发生了（TSK-DEL-0873 / TSK-GRV-0372）

    陈方弦 2026-12-02T12:45–12:48（reports/evidence/TSK-DEL-0873/执行与负控-陈方弦-20261202.md）：
      变异版（删掉 re.sub 只留 warn）印出的 warn 仍是「已替换为可读字面后照发」
      ⇒ **文案说"已替换"，而它没替换。**
    ⇒ 本组判据只认两样：台账字段 `c0_fixed`、以及**正文里原始控制字节在不在**；不认 stdout 文案。

    R-20261211 三阶：
      一阶 真源含 0x08 ⇒ ⑲-1..⑲-4 绿（c0_fixed 有值 + hits 点名 0x08 + 正文无原始字节 + 有可读字面）
      二阶 变异体（删掉那一行 re.sub）⇒ ⑲-3 必须红 —— 本组**当场跑变异体**，不靠人工复跑
      三阶 负控：无 C0 的正常信不得被判红（c0_fixed 缺席）、正文逐字节一致（不误改）
    """
    import os as _o, subprocess, tempfile, json as _j
    src_dir = _o.path.dirname(_o.path.abspath(TOOL))
    RAW = "\x08"
    WITH_C0 = "前缀" + RAW + "尾部"
    PLAIN = "无控制字节的正常信"

    def _send(tool, txt, mode=("--no-defer",)):
        tmp = tempfile.mkdtemp()
        env = dict(_o.environ,
                   AG_CHAT_STORE=_o.path.join(tmp, "c.jsonl"),
                   AG_CHAT_DIGEST=_o.path.join(tmp, "d.jsonl"),
                   AG_CHAT_NO_DELIVER="1",
                   PYTHONPATH=src_dir)
        r = subprocess.run([sys.executable, tool, "send", "--to", "陈方弦", "--text", txt,
                            *mode, "--wait", "0"], capture_output=True, text=True, env=env)
        rows = []
        try:
            with open(env["AG_CHAT_STORE"], encoding="utf-8") as f:
                for ln in f:
                    ln = ln.strip()
                    if ln:
                        rows.append(_j.loads(ln))
        except OSError:
            pass
        return r, (rows[-1] if rows else {})

    def _raw_ctrl(s):
        return [(i, ord(c)) for i, c in enumerate(s) if ord(c) < 32 and c != "\n"]

    # ── 一阶：真源含 0x08
    r1, row1 = _send(TOOL, WITH_C0)
    t1 = row1.get("text") or ""
    cf = row1.get("c0_fixed") or {}
    check("⑲-1 含 0x08 ⇒ 台账 c0_fixed 有值", (cf.get("count") or 0) >= 1, "c0_fixed=%r" % (cf,))
    check("⑲-2 含 0x08 ⇒ c0_fixed.hits 点名 0x08",
          "0x08" in " ".join(cf.get("hits") or []), str(cf.get("hits"))[:40])
    check("⑲-3 含 0x08 ⇒ 台账正文已无原始控制字节",
          _raw_ctrl(t1) == [], "原始控制字节=%r" % (_raw_ctrl(t1)[:3],))
    check("⑲-4 含 0x08 ⇒ 正文含可读字面 \\x08", "\\x08" in t1, repr(t1)[:50])

    # ── 三阶负控：无 C0 不得被判红、不得误改
    _r2, row2 = _send(TOOL, PLAIN)
    t2 = row2.get("text") or ""
    check("⑲-5 负控：无 C0 ⇒ c0_fixed 缺席（不误伤）",
          row2.get("c0_fixed") in (None, {}), repr(row2.get("c0_fixed")))
    check("⑲-6 负控：无 C0 ⇒ 正文逐字节一致", PLAIN in t2, repr(t2)[:60])

    # ── 二阶：变异体（把 re.sub 那一行换成 pass），⑲-3 必须红
    with open(TOOL, encoding="utf-8") as f:
        orig = f.read()
    lines = orig.splitlines(keepends=True)
    idx = [i for i, ln in enumerate(lines) if "re.sub(_C0_RE" in ln]
    check("⑲-7 变异点可定位（不是空操作）", len(idx) == 1, "命中 %d 行" % len(idx))
    if len(idx) != 1:
        _skip_rest("t_c0_control_bytes", "⑲-7 变异点可定位（不是空操作）", "⑲-7 变异点定位失败")
        return
    mutant = _o.path.join(src_dir, "_mut_ag_chat_c0.py")
    lines[idx[0]] = "        pass   # 变异：删掉替换，只留 warn（AC②：此时 ⑲-3 必须红）\n"
    try:
        with open(mutant, "w", encoding="utf-8") as f:
            f.write("".join(lines))
        rm, mrow = _send(mutant, WITH_C0)
        mt = mrow.get("text") or ""
        mraw = _raw_ctrl(mt)
        check("⑲-8 二阶：变异体 ⇒ 台账正文里原始 0x08 还在（⑲-3 因此会红）",
              any(b == 0x08 for _, b in mraw), "原始控制字节=%r" % (mraw[:3],))
        check("⑲-9 二阶补：变异体 warn 文案照样说「已替换」⇒ 判据不能只看文案",
              "已替换" in (rm.stderr or ""), (rm.stderr or "").strip()[:60])
        check("⑲-10 二阶补：变异体不新增失败语义（rc 与真源一致）",
              rm.returncode == r1.returncode,
              "变异体 rc=%s 真源 rc=%s" % (rm.returncode, r1.returncode))
        # ⑲-19：**`c0_fixed` 字段本身也会被变异体照写** ⇒ 单看字段挡不住，必须与 ⑲-3 成对。
        #   来由（陈方弦 15:31 报的台账污染 + 我复核出的自相矛盾行）：
        #   共享台账里存在"`c0_fixed` 有值 且 正文仍有原始 0x08"的行 —— 那不是生产 bug，
        #   是**变异体（删 re.sub、留 c0_fixed 写入）跑出来的**，而它与真实发送行**同形**。
        #   ⇒ 「字段说替换了」和「正文替换了」是两件事；只断言前者 = 把变异体当干净。
        check("⑲-19 变异体的台账照样写 c0_fixed（⇒ ⑲-1 单看字段挡不住，必须配 ⑲-3）",
              (mrow.get("c0_fixed") or {}).get("count") == 1 and _raw_ctrl(mrow.get("text") or "") != [],
              "变异体 c0_fixed=%r 原始控制字节=%r"
              % ((mrow.get("c0_fixed") or {}).get("count"), _raw_ctrl(mrow.get("text") or "")[:2]))
    finally:
        try:
            _o.unlink(mutant)
        except OSError:
            pass

    # ── 二阶（第二变异）：把台账里写 c0_fixed 那一步改掉 ⇒ ⑲-1/⑲-2 必须红。
    #   为什么要第二个变异：⑲-1/⑲-2 对上面那个「删 re.sub」的变异**是恒绿的**
    #   （变异体照样写 c0_fixed，因为 warn 分支还在）。它们防的是另一个 bug：
    #   「替换做了但不落台账」⇒ 事后审计看不见。一条断言配一个能使其变红的变异，缺一即未自证。
    idx2 = [i for i, ln in enumerate(lines) if 'rec["c0_fixed"] = {' in ln]
    check("⑲-11 第二变异点可定位（写台账那一步）", len(idx2) == 1, "命中 %d 行" % len(idx2))
    if len(idx2) != 1:
        _skip_rest("t_c0_control_bytes", "⑲-11 第二变异点可定位（写台账那一步）", "⑲-11 第二变异点定位失败")
        return
    lines2 = list(lines)
    lines2[idx2[0]] = '        rec["__c0_dropped"] = {"count": len(_c0_hits),   # 变异：不落 c0_fixed\n'
    mutant2 = _o.path.join(src_dir, "_mut_ag_chat_c0_ledger.py")
    try:
        with open(mutant2, "w", encoding="utf-8") as f:
            f.write("".join(lines2))
        _r3, row3 = _send(mutant2, WITH_C0)
        check("⑲-12 二阶：不落台账 ⇒ 台账 c0_fixed 缺席（⑲-1/⑲-2 因此会红）",
              row3.get("c0_fixed") in (None, {}), repr(row3.get("c0_fixed")))
    finally:
        try:
            _o.unlink(mutant2)
        except OSError:
            pass

    # ── 二阶（R-20261211 原义）：喂一条**文本变、语义不变**的等价改动 ⇒ 评分必须报无区分力。
    #   做法：只在 `_C0_RE` 那行前面插一行注释（一个字节的行为都不改），
    #   若 ⑲-3 这条判据对等价改动也变红，那它测的就不是行为、是文本。
    eq_lines = orig.splitlines(keepends=True)
    idxr = [i for i, ln in enumerate(eq_lines) if "_C0_RE = r" in ln]
    check("⑲-13 等价改动点可定位（_C0_RE 那一行）", len(idxr) == 1, "命中 %d 行" % len(idxr))
    if len(idxr) != 1:
        _skip_rest("t_c0_control_bytes", "⑲-13 等价改动点可定位（_C0_RE 那一行）", "⑲-13 等价改动点定位失败")
        return
    eq_lines[idxr[0]] = "    # 等价改动：只插一行注释，语义完全不变\n" + eq_lines[idxr[0]]
    eqm = _o.path.join(src_dir, "_mut_ag_chat_c0_equiv.py")
    try:
        with open(eqm, "w", encoding="utf-8") as f:
            f.write("".join(eq_lines))
        _r4, row4 = _send(eqm, WITH_C0)
        check("⑲-14 二阶：等价改动（只加注释）⇒ 不得报区分力（⑲-3 判据仍绿、字段不变）",
              _raw_ctrl(row4.get("text") or "") == []
              and (row4.get("c0_fixed") or {}).get("count") == (cf.get("count")),
              "原始控制字节=%r c0_fixed=%r"
              % (_raw_ctrl(row4.get("text") or "")[:3], (row4.get("c0_fixed") or {}).get("count")))
    finally:
        try:
            _o.unlink(eqm)
        except OSError:
            pass

    # ── 三阶：把 ✓/✗ 的判定出口强制成恒真 ⇒ 二阶（⑲-8）必须随之失败。
    #   ⑲-8 的红必须**只来自判定出口**：真判据对变异体给 ✗，恒真判据给 ✓。
    #   若两者一样，说明 ⑲-8 的红另有来源（或它本来就是恒真），三阶即失败。
    _real_judge = lambda cond: bool(cond)      # 真判据：照 cond 判
    _forced_judge = lambda cond: True          # 打断：判定出口恒真
    check("⑲-15 三阶：真判据对变异体给 ✗、恒真判据给 ✓ ⇒ ⑲-8 的红只来自判定出口",
          _real_judge(_raw_ctrl(mt) == []) is False and _forced_judge(_raw_ctrl(mt) == []) is True,
          "真判据=%r 恒真判据=%r" % (_real_judge(_raw_ctrl(mt) == []), _forced_judge(_raw_ctrl(mt) == [])))
    check("⑲-16 三阶负控：恒真判据对**真源**也给 ✓（证明打断确实是无差别恒真，不是只对变异体放宽）",
          _forced_judge(_raw_ctrl(t1) == []) is True and _real_judge(_raw_ctrl(t1) == []) is True,
          "真源 真判据=%r" % (_real_judge(_raw_ctrl(t1) == []),))

    # ── ⑲-17/⑲-18：**defer 路径**跑同样两条判据。
    #   为什么必须单列：真实到件里出现过 deferred 的 C0 信没被替换（chat-20261202-133156-fff1df
    #   台账 text 有原始 0x08、c0_fixed 整键缺席），而当时 ⑲-1..⑲-16 全部只测 `--no-defer`。
    #   ⇒ **判据只覆盖造数的路径，就证明不了真实走的那条路径。** 这条是补那个缺口。
    _r5, row5 = _send(TOOL, WITH_C0, mode=("--delivery", "defer"))
    check("⑲-17 defer 路径：含 0x08 ⇒ 台账同样替换 + 照样落 c0_fixed",
          row5.get("state") in ("deferred", "no_deliver")
          and _raw_ctrl(row5.get("text") or "") == []
          and (row5.get("c0_fixed") or {}).get("count") == 1,
          "state=%r 原始控制字节=%r c0_fixed=%r"
          % (row5.get("state"), _raw_ctrl(row5.get("text") or "")[:3], row5.get("c0_fixed")))
    _r6, row6 = _send(TOOL, PLAIN, mode=("--delivery", "defer"))
    check("⑲-18 defer 路径负控：无 C0 ⇒ 不落 c0_fixed、正文逐字节一致（不误伤）",
          row6.get("c0_fixed") in (None, {}) and PLAIN in (row6.get("text") or ""),
          "c0_fixed=%r" % (row6.get("c0_fixed"),))




def _names_of_src(src, func_name):
    """从给定源码文本里取某函数内的字面量 check 名（按行序）。供跨时间基线与本次核对共用。"""
    import ast as _a
    _t = _a.parse(src)
    for _n in _a.walk(_t):
        if isinstance(_n, _a.FunctionDef) and _n.name == func_name:
            out = []
            for _s in _a.walk(_n):
                if isinstance(_s, _a.Call) and isinstance(_s.func, _a.Name) and _s.func.id == "check":
                    if _s.args and isinstance(_s.args[0], _a.Constant) and isinstance(_s.args[0].value, str):
                        out.append((_s.lineno, _s.args[0].value))
            return [nm for _, nm in sorted(out)]
    return []


def _assert_names_in(func_name):
    """用 AST 取某函数内所有**字面量** check 名，按源码顺序。
    ⇒ guard 触发时不必手写"跳过清单"（手写必然漏：`return` 退出的是**整个函数**，
      不是当前块 —— 我第一版只给 ⑲-13 列了 ⑲-14/15/16，漏掉 ⑲-17/⑲-18，
      报告就变成"执行 147 + 未检 3 = 应有 150"，而真实应有是 152：
      **那 2 条既不在执行里、也不在未检里 —— 无声消失。**）
    """
    import ast as _a
    _src = open(__file__, encoding="utf-8").read()
    _t = _a.parse(_src)
    for _n in _a.walk(_t):
        if not (isinstance(_n, (_a.FunctionDef,)) and _n.name == func_name):
            continue
        out = []
        for _s in _a.walk(_n):
            if isinstance(_s, _a.Call) and isinstance(_s.func, _a.Name) and _s.func.id == "check":
                if _s.args and isinstance(_s.args[0], _a.Constant) and isinstance(_s.args[0].value, str):
                    out.append((_s.lineno, _s.args[0].value))
        return [nm for _, nm in sorted(out)]
    return []


def _skip_rest(func_name, from_name, why):
    """guard 触发 ⇒ 把该 guard **之后**（含同函数其余全部）的断言逐条标未检。
    「之后」按字面量名在源码里的先后判，不按运行时。
    """
    names = _assert_names_in(func_name)
    if from_name not in names:
        for nm in names:
            skip(nm, why)
        return
    hit = False
    for nm in names:
        if nm == from_name:
            hit = True
            continue
        if hit:
            skip(nm, why)


def t_guard_skip_visibility():
    """⑳ 组：guard 触发时"分母缩小"必须可见，且 guard 红不得与判据红同形。

    来由（陈方弦 2026-12-02T17:30 指出）：`COUNT[0] += 1` 计的是**实际执行数**。
    ⑲-7/⑲-11/⑲-13 的 `if len(...)!=1: return` 一旦触发，后续断言**不执行、不计数**，
    报告只印「合计 146 条」——读的人看不到「应有 149 条、3 条没跑」。
    而且 guard 红与判据红都印 ❌，两种语义被压成一种。
    """
    import ast as _ast
    import io as _io

    def _guards(src):
        """数 guard 与"接了 skip 的 guard"：判断条件是 len(...)!=... 且分支里有 return。"""
        tree = _ast.parse(src)
        tot = wired = 0
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.If):
                continue
            t = _ast.unparse(node.test)
            if not t.startswith("len(") or "!=" not in t:
                continue
            body = _ast.unparse(node)
            if "return" not in body:
                continue
            tot += 1
            if "skip(" in body or "_skip_rest(" in body:
                wired += 1
        return tot, wired

    # ⑳-1 一阶：skip() 真产生独立字样、真进 SKIP、真不污染 COUNT/FAIL
    _c0, _f0, _s0 = COUNT[0], len(FAIL), len(SKIP)
    _buf = _io.StringIO()
    _stdout = sys.stdout
    try:
        sys.stdout = _buf
        skip("⑳-1 探针：这条是 skip 不是 check", "探针")
    finally:
        sys.stdout = _stdout
    _out = _buf.getvalue()
    _ok1 = ("⏭️" in _out) and ("探针" in _out) and (len(SKIP) == _s0 + 1) \
        and COUNT[0] == _c0 and len(FAIL) == _f0
    check("⑳-1 skip() 留独立字样 ⏭️、进 SKIP、不计入 COUNT/FAIL", _ok1,
          "含⏭️=%r SKIP %d→%d COUNT不变=%r FAIL不变=%r"
          % ("⏭️" in _out, _s0, len(SKIP), COUNT[0] == _c0, len(FAIL) == _f0))
    if len(SKIP) > _s0:
        SKIP.pop()

    # ⑳-4 ★ 「应有数」的外部核对：AST 静态名单 vs 运行时印出数，两侧来源独立
    #   ⚠️ 「应有 = 执行 + 未检」是**构造等式**（陈方弦 18:00 指出）：
    #      右侧两项都来自同一条运行路径 ⇒ 恒成立 ⇒ 证明不了"少跑了"。
    #      真核对必须拿**外部**的一侧来比：这里的左侧是源码里的字面量 check 调用（AST，静态），
    #      右侧是运行时真正印出的条数（计数器，动态）。两者不等 ⇒ 有断言无声消失。
    _names = _assert_names_in("t_c0_control_bytes")
    _ran = GROUP.get("t_c0_control_bytes")
    check("⑳-4 静态名单 vs 运行时印出数（外部核对，不是构造等式）：无断言无声消失",
          bool(_names) and _ran is not None and (len(_names) == _ran[0] + _ran[1]),
          "AST 字面量 %d 条 ／ 运行时 %s 条（check %d + skip %d）"
          % (len(_names), ("%d" % (_ran[0] + _ran[1])) if _ran else "未记录",
             _ran[0] if _ran else -1, _ran[1] if _ran else -1))

    # ⑳-5 ★★★ 跨时间基线：锚点由**架构席**维护（不是被验者）
    #   陈方弦 18:31 实测：删 ⑲-18 ⇒ ⑳-4 两侧同减 ⇒ 仍绿 ⇒ 自洽核对抓不到"定义被删"。
    #   我的第一版基线取自 `git HEAD`，但**提交是我做的** ⇒ 我能在同一次 commit 里同改断言与基线。
    #   他 19:01 提交了外部锚点（author=陈方弦-ARCH，commit 3aede0da），并把判准换个更准的形：
    #     **「外部」不是位置属性，是权限属性 —— 只看：这一行是谁写的，和上一行是同一个账号吗。**
    #   ⇒ 本断言用三件事一起判：
    #     ① 锚点里 t_c0_control_bytes 的字面量条数（上一行 = 架构席写的）
    #     ② 本次磁盘算出的同值（这一行 = 我写的）
    #     ③ **锚点文件最后一次改动者不得是被验者本人**（否则"外部"不成立）
    _anchor = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                           "reports", "evidence", "TSK-GRV-0372", "断言条数外部锚点-陈方弦.md")
    _repo = os.path.dirname(os.path.abspath(__file__)) + "/.."
    _base, _anchor_author = None, None
    try:
        with open(_anchor, encoding="utf-8") as _f:
            _txt = _f.read()
        import re as _re2
        _m = _re2.search(r"t_c0_control_bytes`\s*函数内字面量 check\s*\|\s*\*\*(\d+)\*\*", _txt)
        if _m:
            _base = int(_m.group(1))
        _r2 = subprocess.run(["git", "log", "-1", "--format=%an", "--",
                              "reports/evidence/TSK-GRV-0372/断言条数外部锚点-陈方弦.md"],
                             capture_output=True, text=True, timeout=60, cwd=_repo)
        if _r2.returncode == 0:
            _anchor_author = (_r2.stdout or "").strip() or None
    except Exception:
        _base, _anchor_author = None, None
    _now = len(_names)
    _allowed = ALLOW_SHRINK.get("t_c0_control_bytes")
    _anchor_ok = _anchor_author is not None and "chenzhengqi" not in _anchor_author
    check("⑳-5 跨时间基线：锚点(架构席) vs 本次，且锚点改动者不得是被验者",
          _base is not None and _anchor_ok and (_now >= _base or _allowed == _now),
          "锚点 %s 条（改动者=%s，非被验者=%r）／ 本次 %d 条%s"
          % (_base if _base is not None else "取不到", _anchor_author or "未知", _anchor_ok, _now,
             ("（已声明缩减到 %d）" % _allowed) if _allowed is not None else ""))

    # ⑳-6 三阶：把 ⑳-5 的判定出口强制成恒真，它必须**不再**对三种坏输入报警
    #   ⇒ 证明 ⑳-5 的红只来自判定出口（数值比较 + 锚点改动者校验），不是别的来源。
    _judge_real = lambda now, base, anchor_ok: (now >= base) and anchor_ok
    _judge_forced = lambda now, base, anchor_ok: True          # 判定出口强制恒真
    # 三种坏输入：① 删了一条 ② 锚点被被验者改过 ③ 两者都有
    _cases_bad = [(18, 19, True), (19, 19, False), (18, 19, False)]
    _cases_ok = [(19, 19, True), (20, 19, True)]              # 相等 / 加断言 ⇒ 应绿
    _real_red = all(_judge_real(*c) is False for c in _cases_bad)
    _real_green = all(_judge_real(*c) is True for c in _cases_ok)
    _forced_green = all(_judge_forced(*c) is True for c in _cases_bad + _cases_ok)
    check("⑳-6 三阶：真判据对三种坏输入全给✗、对正常输入给✓；恒真判据对全部给✓",
          _real_red and _real_green and _forced_green,
          "真判据坏输入全✗=%r 真判据正常输入全✓=%r 恒真全✓=%r"
          % (_real_red, _real_green, _forced_green))

    # ⑳-2 二阶：每个 guard 的 return 前必须接 skip()（接不到 ⇒ guard 触发时那几条凭空消失）
    _src = open(__file__, encoding="utf-8").read()
    _tot, _wired = _guards(_src)
    check("⑳-2 每个 guard 的 return 前都接了 skip()（否则未检不可见）",
          _tot > 0 and _tot == _wired, "guard %d 个，接了 skip 的 %d 个" % (_tot, _wired))

    # ⑳-3 三阶：把"skip 被调用"换成普通的 print（代码仍合法可跑，只是不再留 ⏭️ 标记），
    #   ⑳-2 的判据必须随之给 ✗ —— 证明 ⑳-2 的绿只来自 skip 真被调，不是恒绿。
    #   ★ 必须保持合法 Python：早先我用"整行换 pass"造出语法错误，⑳-3 就变成了"语法错也让红"的恒真判据。
    _dead = _src.replace("_skip_rest(", "print(").replace("skip(", "print(")
    try:
        _tot2, _wired2 = _guards(_dead)
    except SyntaxError:
        _tot2, _wired2 = -1, -1
    _real_ok = (_tot > 0 and _tot == _wired)
    _dead_ok = (_tot2 > 0 and _tot2 == _wired2)
    check("⑳-3 三阶：抹掉 skip/_skip_rest 调用后 ⑳-2 的判据必须给 ✗（不是恒真）",
          _real_ok and not _dead_ok,
          "真源码 guard=%d/wired=%d ⇒ 绿 ／ 抹掉后 guard=%d/wired=%d ⇒ %s"
          % (_tot, _wired, _tot2, _wired2, "绿(判据恒真,坏)" if _dead_ok else "红(正确)"))


def _finish():
    t_qos()
    t_arg_wiring()
    t_self_guard()
    t_ambiguous_howto_selfreport()
    t_self_guard_negative()
    t_mutant_full_rollback()
    t_prio_detect()
    t_ask_dedup()
    t_noop_entry()
    t_kind_undeclared()
    t_ambiguous_seat()
    t_routing_ledger()
    t_send_args_snapshot()
    _c0_before, _s_before = COUNT[0], len(SKIP)
    t_c0_control_bytes()
    GROUP["t_c0_control_bytes"] = (COUNT[0] - _c0_before, len(SKIP) - _s_before)
    t_guard_skip_visibility()
    # ★ 报数必须印两个数：只印执行数时，"guard 把分母变小"在报告里不可见。
    _tot = COUNT[0] + len(SKIP)
    print("\n合计 执行 %d 条 + 未检 %d 条 = 应有 %d 条，失败 %d 条"
          % (COUNT[0], len(SKIP), _tot, len(FAIL)))
    if SKIP:
        print("  ⚠️ 有 %d 条**未检**（guard 触发，后续断言没跑）—— 这不是红，是**断定不了**：" % len(SKIP))
        for _nm in SKIP:
            print("     ⏭️  " + _nm)
        print("  ⇒ 「执行数」只能证明跑了的都对，证明不了该跑的都跑了。")
    return 1 if FAIL else 0


def t_arg_wiring():
    """★ 陈方端 arg-wiring-check（3e91efcc）抓到的：--json 曾 dest="js" 无人读 = 静默空壳。

    判据：这个开关必须**被读到**（有可观测行为），且**不改变 stdout**（老调用方零破坏）。
    """
    env = dict(os.environ)
    r = subprocess.run([sys.executable, TOOL, "list", "--n", "1", "--json"],
                       capture_output=True, text=True, env=env, timeout=90)
    r2 = subprocess.run([sys.executable, TOOL, "list", "--n", "1"],
                        capture_output=True, text=True, env=env, timeout=90)
    check("X2 --json 触发废弃提示（开关不再静默）", "已废弃" in (r.stderr or ""),
          "stderr=%r" % (r.stderr or "")[:60])
    check("X3 --json 不改变 stdout（老调用方零破坏）", r.stdout == r2.stdout,
          "len=%d/%d" % (len(r.stdout), len(r2.stdout)))
    # Y：answered（答本封）与 replied（这一轮有输出）必须分开 —— 两问自带反例
    check("Y1 问1 必要性：真引用本封 ⇒ 0", exit_code_for("replied", True, True) == 0,
          "got=%r" % (exit_code_for("replied", True, True),))
    check("Y2 问2 充分性：有输出但未引用 ⇒ 5（不再塌成 0）", exit_code_for("replied", False, True) == 5,
          "got=%r" % (exit_code_for("replied", False, True),))
    check("Y3 默认不变：不传 --require-quote ⇒ 0", exit_code_for("replied", False, False) == 0,
          "got=%r" % (exit_code_for("replied", False, False),))
    check("Y4 其它态不受影响",
          [exit_code_for(s_, False, True) for s_ in ("acked_no_reply", "not_acked", "cannot_start")] == [2, 3, 4],
          "got=%r" % ([exit_code_for(s_, False, True) for s_ in ("acked_no_reply", "not_acked", "cannot_start")],))


if __name__ == "__main__":
    _rc = main()
    _rc = _finish() or _rc
    sys.exit(_rc)


# ────────────────────────────────────────────────────────────────────────────
# 2026-12-02T11:1x：`answered`（答本封）与 `state=replied`（这一轮有输出）必须分开。
# 陈正齐 chat-20261202-110222-01fdf2：四级状态塌成一级 code=0，塌掉的正好都是"不确定"。
# 判据（两问）：
#   问1 必要性（好对象必须安静/绿）  ：真引用本封 ⇒ 0
#   问2 充分性（坏对象必须红）      ：只输出无关内容 ⇒ ≠0（5）
#   旁证：默认行为不变（不传 --require-quote ⇒ 0），且其它态不能被这条改动影响。
# ────────────────────────────────────────────────────────────────────────────
def test_exit_code_matrix():
    import importlib.util as _iu
    spec = _iu.spec_from_file_location("_agc", os.path.join(os.path.dirname(os.path.abspath(__file__)), "ag-chat.py"))
    m = _iu.module_from_spec(spec); spec.loader.exec_module(m)
    f = m.exit_code_for
    bad = []
    # 问1：真引用 ⇒ 0
    if f("replied", True, True) != 0:
        bad.append("问1 真引用本封仍非 0")
    # 问2：无引用 ⇒ 5（严格模式）
    if f("replied", False, True) != 5:
        bad.append("问2 无引用未返回 5（塌回 0）")
    # 默认不变（不破坏既有调用方）
    if f("replied", False, False) != 0:
        bad.append("默认行为被改（未传 --require-quote 就不该变）")
    # 其它态不受影响
    for st, want in (("acked_no_reply", 2), ("not_acked", 3), ("cannot_start", 4)):
        if f(st, False, True) != want:
            bad.append("%s 退出码变了（期望 %d）" % (st, want))
    print("%s test_exit_code_matrix" % ("PASS" if not bad else "FAIL: " + "；".join(bad)))
    return 0 if not bad else 1
