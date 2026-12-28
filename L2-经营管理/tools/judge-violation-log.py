#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据违反记录（append-only）—— arch 陈方弦 2026-11-28 15:02 提的缺口：

    「判据的违反记录若只存在聊天里，它的存活期就是这次会话。」

今晚（2026-11-28）「判别人的件，检索词必须取自被查件的词表」这条判据被违反了 9 次
（我 5 次 / 陈方弦 4 次），全部只在 chat 里 —— 聊天不是台账，压缩一次就没了。

本工具只做三件事：
  1) 追加一条违反记录（flock 串行 + 整行原子写，禁止读改写）
  2) 按判据 id / 席位列（统计"哪条判据最容易被违反"）
  3) 每条记录强制五要素：判据id / 谁违反 / 用了什么词 / 应该用什么 / 当场证据

★ 谁违反谁自己记（--by 只能写自己的席位；本工具不代他席落笔 —— L1 红线 2）。

用法：
  python3 tools/judge-violation-log.py add \
      --rule §9.58-检索词 --by 陈方锦 \
      --used "sign_hash_conflict" --should "从被查件抽词表：grep -o '【[^】]*】' 被查件 | sort -u" \
      --evidence "reports/evidence/用例核验-0633-0634-20261128T1350.txt" \
      --scene "拿自己的字段名去 grep 别人的 note，得到 0 就差点报假红"
  python3 tools/judge-violation-log.py list [--rule §9.58-检索词] [--by 陈方弦]
"""
import fcntl
import json
import os
import sys
from datetime import datetime, timezone, timedelta

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.environ.get("JUDGE_VIOLATION_LOG") or os.path.join(ROOT, "reports", "evidence", "judge-violations.jsonl")
CST = timezone(timedelta(hours=8))

REQUIRED = ("rule", "by", "used", "should", "evidence", "scene")


def now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")



def _clean_names(c):
    """§9.80b（arch 陈方弦 2026-11-28 15:54）：成员判断的前提是「集合里只有合法成员」。

    反例（我 15:40 的 bug）：names 里混进 None ⇒ `None in names` 为真 ⇒ 命中第一个"字段也为空"的 clone
    ⇒ 10 行历史全归 QWFN。**没有键 ⇒ 缺失被读成『不存在这个人』；有键、键是 None ⇒ 缺失被读成『具体某个人』。**
    后者更隐蔽：报表上出现了一个名字，没人会去怀疑它。
    """
    nm = {c.get("dsh_title"), c.get("ledger_actor"), c.get("clone_id"), c.get("seat")}
    out = {x for x in nm if isinstance(x, str) and x.strip()}
    # 空位必须留在空位里（断言本身不是机制，机制是 out 不含空值 + selftest 每次写都跑）
    for x in nm - out:
        if x is not None and not (isinstance(x, str) and x.strip()):
            raise ValueError("E_EMPTY_MEMBER: 非法成员 %r（只允许非空字符串）" % (x,))
    return out


def _selftest_classifier():
    """每次 add/stats 都跑（零子进程、纯内存）：证明"空值不会变成具体的人"这条仍然成立。

    门槛（arch §七）：新增一件的门槛不是"能被反复跑"，而是"被某个不由人记得的机制反复跑"
    ⇒ 所以它挂在写入路径上，不靠人加参数。
    """
    c_none = {"clone_id": "QWFN", "dsh_title": None, "ledger_actor": None, "seat": None}
    assert _clean_names(c_none) == {"QWFN"}, "E_EMPTY_MEMBER: 空字段混进了成员集合"
    # 复刻 15:40 那个 bug 的形状：by_input=None 时不得命中任何"字段也空"的克隆
    hits = set()
    for c in ({"clone_id": "QWFN", "seat": None}, {"clone_id": "chenfangjin", "dsh_title": "陈方锦"}):
        if None in _clean_names(c):   # 修复前这里会为真
            hits.add(c.get("clone_id"))
    assert not hits, "E_EMPTY_MEMBER: None 仍然能命中克隆 %s" % hits
    return True


def _resolve_identity(sess):
    """sid → clone（判据 §9.64：凡『只能写自己』的字段，必须在写入时用会话→分身映射校验）。

    只在文档里写「只能写自己」= 把机制降级成礼貌用语。
    返回 (names, clone_id, verified, why)：
      names  = 该 clone 允许写进 --by 的取值（dsh_title / ledger_actor / clone_id / seat）
      verified=False 时调用方必须写 by_unverified: true（"身份不可核"是必须被看见的事实，不是省掉的键）
    """
    try:
        d = json.load(open(CLONES, encoding="utf-8"))
        cs = d.get("clones") or []
    except Exception as e:
        return set(), None, False, "clones.json 读不了: %s" % e
    if not sess:
        return set(), None, False, "无 by_session（环境未提供 DSH_SESSION_ID）"
    hit = [c for c in cs if isinstance(c, dict) and c.get("sid_current") == sess]
    if hit:
        c = hit[0]
        return _clean_names(c), c.get("clone_id"), True, "sid_current 命中"
    hist = [c for c in cs if isinstance(c, dict)
            and any(isinstance(h, dict) and h.get("sid") == sess for h in (c.get("sid_history") or []))]
    if len(hist) == 1:
        c = hist[0]
        return _clean_names(c), c.get("clone_id"), False, "仅在 sid_history 命中（历史绑定，可能是复用 sid）"
    if len(hist) > 1:
        return set(), None, False, "sid_history 命中 %d 个 clone（歧义）" % len(hist)
    return set(), None, False, "sid 未在 clones.json 登记"


def cmd_add(a):
    missing = [k for k in REQUIRED if not str(getattr(a, k) or "").strip()]
    if missing:
        print(json.dumps({"ok": False, "code": "E_VIOLATION_INCOMPLETE",
                          "message": "五要素缺一不可（缺了就只是一句道歉，不是记录）",
                          "missing": missing}, ensure_ascii=False))
        return 2
    sess = os.environ.get("DSH_SESSION_ID", "").strip()
    _selftest_classifier()   # 每次写入前自证：空值不会变成具体的人
    names, clone_id, verified, why = _resolve_identity(sess)
    # §9.72（arch 陈方弦 2026-11-28 15:36）：校验可以宽松（多别名好事），**落盘必须归一化**。
    # 反例实测：--by chenfangxian 与 --by 陈方弦 两次都合法，落盘原样存 ⇒ stats 出现
    # {"chenfangxian":1,"陈方弦":1} = 一个人被拆成两行 ⇒ 所有按 by 分组的统计都在依赖输入者的拼写习惯。
    rec = {"ts": now_iso(), "rule": a.rule,
           "by": clone_id or a.by,
           "by_input": a.by}
    if clone_id and a.by != clone_id:
        rec["by_input"] = a.by
    # §9.64①：--by 必须等于本会话分身的某个身份名 ⇒ 否则拒写（先例：mem-write.py 的 SESSION_CLONE_MISMATCH）
    if verified and names and a.by not in names:
        print(json.dumps({"ok": False, "code": "E_BY_MISMATCH",
                          "message": "『只能写自己』是机制不是礼貌用语：--by 必须是本会话分身自己的身份名",
                          "by": a.by, "by_session": sess, "clone_id": clone_id,
                          "allowed": sorted(names)}, ensure_ascii=False))
        return 2
    if clone_id:
        rec["by_clone"] = clone_id
    if sess:
        rec["by_session"] = sess
    # §9.64②：身份不可核时必须留下这条事实（不写占位串，也不静默省略）
    if not verified:
        rec["by_unverified"] = True
        rec["by_unverified_why"] = why
    for k in ("used", "should", "evidence", "scene"):
        rec[k] = str(getattr(a, k)).strip()
    if a.cost:
        rec["cost"] = a.cost
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with open(LOG, "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    print(json.dumps({"ok": True, "logged": rec, "file": LOG}, ensure_ascii=False))
    return 0


def _rows():
    if not os.path.exists(LOG):
        return []
    out = []
    with open(LOG, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
    return out


def cmd_list(a):
    rows = _rows()
    if a.rule:
        rows = [r for r in rows if r.get("rule") == a.rule]
    if a.by:
        rows = [r for r in rows if r.get("by") == a.by]
    print(json.dumps({"ok": True, "n": len(rows), "rows": rows}, ensure_ascii=False, indent=1))
    return 0


def _canonical(r):
    """§9.72：分组键一律走 canonical（clone_id）。

    优先级（越靠前越权威）：
      1) by_session → clones.json 反查（唯一可信来源；sid_current / sid_history）
      2) by_clone 字段
      3) by / by_input 别名映射（**只在能唯一命中时用**；多命中 ⇒ 显式歧义桶）
      4) 缺失桶（⚠️未核验 / ⚠️未映射 / ⚠️歧义）—— 必须出现，否则缺失会被读成"不存在这个人"

    ★ 2026-11-28 15:40 自曝：本函数第一版把 `r.get("by_input") in names` 写成判据，
      而 by_input 为 None、某些 clone 的 seat 也为空 ⇒ `None in names` 为真 ⇒
      10 行历史全被归到 QWFN（实测 by_seat={"QWFN":10}）。**空值混进集合的成员判断 = 用一个空值冒名顶替。**
    """
    if r.get("by_clone"):
        return r["by_clone"], "by_clone"
    sess = str(r.get("by_session") or "").strip()
    if sess:
        names, cid, verified, why = _resolve_identity(sess)
        if cid:
            return cid, "by_session→clones.json"
        if r.get("by_unverified"):
            return "⚠️未核验(by_unverified)", "by_unverified"
        return "⚠️未映射(sid=%s…)" % sess[:16], "unmapped_session"
    if r.get("by_unverified"):
        return "⚠️未核验(by_unverified)", "by_unverified"
    raw = {x for x in (r.get("by_input"), r.get("by")) if isinstance(x, str) and x.strip()}
    if not raw:
        return "⚠️未映射(空 by)", "unmapped"
    try:
        d = json.load(open(CLONES, encoding="utf-8"))
        hits = set()
        for c in (d.get("clones") or []):
            nm = _clean_names(c)   # 空值不得参与成员判断（§9.80b）
            if raw & nm:
                hits.add(c.get("clone_id"))
        if len(hits) == 1:
            return hits.pop(), "by→clones.json"
        if len(hits) > 1:
            return "⚠️歧义(%s)" % "/".join(sorted(x or "?" for x in hits)), "ambiguous"
    except Exception:
        pass
    return "⚠️未映射(%s)" % sorted(raw)[0], "unmapped"


def cmd_stats(a):
    _selftest_classifier()
    rows = _rows()
    by_rule, by_seat, how_cnt = {}, {}, {}
    for r in rows:
        by_rule[r.get("rule")] = by_rule.get(r.get("rule"), 0) + 1
        k, how = _canonical(r)
        by_seat[k] = by_seat.get(k, 0) + 1
        how_cnt[how] = how_cnt.get(how, 0) + 1
    s = sum(by_seat.values())
    print(json.dumps({"ok": True, "total": len(rows),
                      "by_rule": dict(sorted(by_rule.items(), key=lambda x: -x[1])),
                      "by_seat": dict(sorted(by_seat.items(), key=lambda x: -x[1])),
                      "grouping": how_cnt,
                      "sum_equals_total": s == len(rows),
                      "note": "分组键=canonical(clone_id)；带 ⚠️ 的是显式缺失桶（未核验/未映射），"
                              "它们必须出现，否则缺失会被读成『不存在这个人』"},
                     ensure_ascii=False, indent=1))
    return 0


SUBCMDS = ("add", "list", "stats")


def _did_you_mean(argv):
    """陈方弦 2026-11-28T18:29 §五：差一个字符就从"有输出"变成"无输出"的入口，
    必须自带纠错提示 —— 因为"无输出"会被读成"没有数据"（今晚第 3 次同形）。"""
    for a in argv:
        if not isinstance(a, str) or not a.startswith("-"):
            continue
        cand = a.lstrip("-")
        if cand in SUBCMDS:
            import sys as _s
            _s.stderr.write(
                "error: unrecognized arguments: %s\n"
                "       它是**子命令**，不是开关：python3 tools/judge-violation-log.py %s\n" % (a, cand))
            return 2
    return None


def main():
    import sys as _s
    hint = _did_you_mean(_s.argv[1:])
    if hint is not None:
        return hint
    p = _UP()
    sub = p.add_subparsers(dest="cmd", required=True)
    ad = sub.add_parser("add")
    ad.add_argument("--rule", required=True, help="判据编号或短语（如 §9.58-检索词）")
    ad.add_argument("--by", required=True, help="违反者席位（只能写自己）")
    ad.add_argument("--used", required=True, help="当时用了什么（原样的词/命令）")
    ad.add_argument("--should", required=True, help="应该用什么（可复算的形式）")
    ad.add_argument("--evidence", required=True, help="当场证据：文件路径或命令输出锚")
    ad.add_argument("--scene", required=True, help="一句话场景：为什么当时没发现")
    ad.add_argument("--cost", default="", help="可选：这次违反的代价（误报/返工）")
    ad.set_defaults(fn=cmd_add)
    ls = sub.add_parser("list")
    ls.add_argument("--rule", default="")
    ls.add_argument("--by", default="")
    ls.set_defaults(fn=cmd_list)
    st = sub.add_parser("stats")
    st.set_defaults(fn=cmd_stats)
    a = p.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
