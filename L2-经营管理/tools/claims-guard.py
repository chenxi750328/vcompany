#!/usr/bin/env python3
"""claims-guard.py —— COG claim 层守护：行数/哈希快照 + **字段级基线校验**
背景：2026-11-19 16:52 后 reports/claims.jsonl 被外部删除（含 30 条写入），无迹可查；
     总裁 2026-11-20 裁：记忆文件不进 git → 更需要独立守护。
用法：claims-guard.py [--quiet] [--stats] [--update-baseline]
退出码：0=正常 1=退化（行数下降/文件缺失）2=不可读 3=字段违规（只判基线之后的新行）

★ 2026-12-04 17:1x（CTO chat-20261204-170323-2540d7）：原来只比行数与 sha，**零字段校验**。
  台账现状（测试席 17:08 实测）：3316 行里中文名 author 2859 / **无 author 435** / 拉丁 ag_id 22；
  同一 clone 两种写法实证 2 个（DP → {陈小九, chenxiaojiu}；chenzhengqi → {陈正齐, chenzhengqi}）。
  ⇒ 按 author 查「谁写过什么」必漏；可靠连字符是 clone_id。

**基线制**（关键设计：历史行不许变成恒红）
  · 基线 = `reports/claims-guard-baseline.json`，三元组：`lines` + **`head_sha16`（前 lines 行的 sha256 前16位，判据）**
    + `recorded_at`（**人读，不作判据**）。为什么时间戳不作判据：写者带旧 ts 追加一行就会被当成
    「基线之前的行」—— 时间戳能被回填逃掉；**行号 + 前缀 sha 才是硬的**（CTO chat-20261204-173843-482e95）。
  · 判定顺序（前面红了就不往下判）：
      1. `cur_lines < baseline.lines` ⇒ 红（行被削）；
      2. **`sha256(前 baseline.lines 行) != baseline.head_sha16` ⇒ 红「基线被改写」**
         （历史整段被替换时不许当成"没有新行"，也不许继续判 A/B/C）；
      3. 通过 1、2 之后，新行 = 行号 > baseline.lines，只对这些行判 A/B/C。
    ★ 早先只比行数、把全档 sha 打印出来却不参与判定 ⇒ **整段历史被替换仍判 ok**（sha 变了也从没比过，
      是装饰）。这是"假绿"的典型：判据看了它却没判它。
  · 明确**不判 payload schema**：台账里至少三种形态（435 行无 author 旧行 / `predicate=conclusion` 行 /
    2843 行 memory-audit 日志 / rule_id 格式行），判 schema 一致会在这些类上恒红。
  · 第一次跑发现没有基线 ⇒ **现场记一个**（此刻行号与 sha），历史行**只报统计、不判红**；
  · 之后只对**基线之后的新行**判三条：
      A `author` 必填                      （缺 ⇒ E_CLAIM_NO_AUTHOR）
      B `author` 必须归一成功（seat 级）     （不在 ⇒ E_CLAIM_AUTHOR_UNKNOWN）
      B' 一个 author 归一出多个 seat ⇒ 红    （不许静默取第一个 ⇒ E_CLAIM_AUTHOR_AMBIGUOUS）
      C 同一 **seat** 的 author 取值集合 ≤1 （历史只有一种写法时引入第二种 ⇒ E_CLAIM_AUTHOR_INCONSISTENT）
        口径说明：归一目标是 seat（ag_id）而不是 clone_id —— chenxiaojiu 有 4 个分身，
        按 clone 归一会把「同一个人的两种写法」误判成歧义。
  · 历史既有的 435 行无 author、2 个双写法 → **只统计**。
    这不是放水：判据若对历史恒红，等于没有判据（没人会看一条永远红的灯）。
  · 新行确认干净后可 `--update-baseline` 推进基线（推进后这些行变历史）。
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import sys
import json, hashlib, os, pathlib, time

BASE = pathlib.Path(__file__).resolve().parent.parent
# env 覆盖点（与 closes-write-guard 的 CLOSES_FILE 同一手法）：
# 让判据件能测**本工具**，而不是在被测物之外复刻一遍逻辑。
CLAIMS = pathlib.Path(os.environ.get("CLAIMS_FILE") or BASE / "reports" / "claims.jsonl")
SNAP = pathlib.Path(os.environ.get("CLAIMS_SNAP") or BASE / "reports" / "claims-guard.jsonl")
BASELINE = pathlib.Path(os.environ.get("CLAIMS_BASELINE")
                        or BASE / "reports" / "claims-guard-baseline.json")


def stat(p: pathlib.Path) -> dict:
    if not p.exists():
        return {"exists": False, "lines": 0, "sha256": None}
    b = p.read_bytes()
    return {"exists": True, "lines": b.count(b"\n") + (0 if b.endswith(b"\n") or not b else 1),
            "sha256": hashlib.sha256(b).hexdigest()[:16]}


def _lines_bytes(p: pathlib.Path):
    """按原样切行（保留行尾），前缀 sha 必须基于**逐字节相同**的行，不能重新序列化。"""
    b = p.read_bytes()
    return b.splitlines(keepends=True)


def prefix_sha16(lines, n: int) -> str:
    """前 n 行的 sha256 前 16 位 —— 基线的硬判据（挡"截断后补假账"）。"""
    return hashlib.sha256(b"".join(lines[:n])).hexdigest()[:16]


def last_snap() -> dict | None:
    if not SNAP.exists():
        return None
    rows = [json.loads(x) for x in SNAP.read_text(encoding="utf-8").splitlines() if x.strip()]
    return rows[-1] if rows else None


def load_baseline() -> dict | None:
    if not BASELINE.exists():
        return None
    try:
        return json.loads(BASELINE.read_text(encoding="utf-8"))
    except ValueError:
        return None


def write_baseline(n: int, head_sha16: str, why: str, whole_sha16: str | None = None) -> dict:
    """基线三元组：lines + head_sha16（**判据**）+ recorded_at（人读，**不作判据**）。

    ★ recorded_at 故意不参与判定：写者带旧 ts 追加一行，就会被当成「基线之前的行」——
      时间戳能被回填逃掉；**行号 + 前缀 sha 才是硬的**（CTO chat-20261204-173843-482e95 裁定）。
    """
    rec = {"lines": n, "head_sha16": head_sha16, "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "why": why}
    if whole_sha16:
        rec["whole_sha16_at_record"] = whole_sha16    # 只为人读对账，不参与判定
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    BASELINE.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rec


def _rows():
    """只读整份台账；解析失败的行也保号（行号必须对得上，不能悄悄跳过）。"""
    out = []
    with CLAIMS.open(encoding="utf-8") as f:
        for ln in f:
            if not ln.strip():
                continue
            try:
                out.append(json.loads(ln))
            except ValueError:
                out.append({"_unparsable": ln[:120]})
    return out


def _Who():
    """复用 claims-who 的解析器（**不建第二份名单**：真源仍是 clones.json / roster / aliases）。"""
    import importlib.util
    p = pathlib.Path(__file__).resolve().parent / "claims-who.py"
    spec = importlib.util.spec_from_file_location("claims_who", str(p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    idx, info, _src, seat_idx, seat_map = mod.build_index()
    return mod, idx, info, seat_idx, seat_map


def _forms_per_seat(mod, seat_idx, rows):
    """按 **seat（ag_id）** 归并 author 写法 —— 不是 clone_id：
    chenxiaojiu 一个 seat 有 4 个分身，按 clone 归一会把"同一个人的两种写法"误判成歧义
    （陈方思 chat-20261204-170549-c9b8b7 的纠正，我原实现按 clone 是错的）。"""
    per = {}
    for r in rows:
        a = r.get("author")
        if not a:
            continue
        for st in mod.resolve_seat(str(a), seat_idx):
            per.setdefault(st, set()).add(str(a))
    return per


def main() -> int:
    q = "--quiet" in sys.argv
    do_stats = "--stats" in sys.argv
    cur = stat(CLAIMS)
    prev = last_snap()
    rec = {"ts": time.time(), "iso": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **cur}
    SNAP.parent.mkdir(parents=True, exist_ok=True)
    with SNAP.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    bad = []      # 退化（原有语义，rc=1）
    viol = []     # 字段违规（新增，rc=3）
    if not cur["exists"]:
        print("CLAIMS-GUARD: DEGRADED claims.jsonl 不存在", file=sys.stderr)
        return 1
    # ★ 退化的判据用**基线**而不是上一次快照：删掉"基线之后刚加的行"不是历史丢失，
    #   它是"加了又撤"。用快照比行数会把这种情况判成退化（我的三阶自证第一次就是被它判红的），
    #   而真正的历史丢失（跌到基线以下）照样抓得到。没有基线时才退回快照口径。
    try:
        rows = _rows()
        mod, idx, info, seat_idx, seat_map = _Who()
    except (OSError, ValueError) as e:
        print(f"UNJUDGEABLE:台账/身份真源不可读（{e}）⇒ rc=2", file=sys.stderr)
        return 2

    lines_b = _lines_bytes(CLAIMS)
    bl = load_baseline()

    # ── 基线缺失：现场记一个（含 head_sha16）──
    if bl is None:
        bl = write_baseline(cur["lines"], prefix_sha16(lines_b, cur["lines"]),
                            "首次运行自动记录（此后只判基线之后的新行）",
                            whole_sha16=cur["sha256"])
        if not q:
            print(f"claims-guard: 已记基线 lines={bl['lines']} head_sha16={bl['head_sha16']}"
                  f"（历史行只统计、不判红）")

    # ── 迁移：旧基线只有全档 sha（挡不住"截断后补假账"）⇒ 用当前前 N 行重算 head_sha16 ──
    if not bl.get("head_sha16"):
        if cur["lines"] < int(bl.get("lines") or 0):
            print(f"CLAIMS-GUARD: BASELINE-REWRITTEN 行数 {cur['lines']} < 基线 "
                  f"{bl.get('lines')} ⇒ 拒绝迁移（旧基线只有全档 sha，迁移等于替篡改背书）",
                  file=sys.stderr)
            return 3
        _n = int(bl.get("lines") or 0)
        _old = bl.get("sha256_16")
        bl = write_baseline(_n, prefix_sha16(lines_b, _n),
                            "补 head_sha（旧基线只有全档 sha）", whole_sha16=cur["sha256"])
        if not q:
            print(f"claims-guard: 基线已迁移（只此一次）lines={_n} "
                  f"head_sha16={bl['head_sha16']}（旧全档 sha={_old}）")

    # ── 人跑 --update-baseline 才推进；自动流程永不推进 ──
    # ★★ 2026-12-04 18:1x（CTO chat-20261204-181530-f76393 裁的 ③a/③b，P0）：
    #   **推进入口不许自己给自己发通行证**。原来这里把 head_sha16 取成「当前文件前 N 行」，
    #   于是「改写历史 + 推进基线」两步 = 合法演进（实测：20 行 → 换掉前 5 行 → 推进 → 再跑绿）。
    #   判序没错（不推进时第 2 步真拦住），错在推进入口不校验"它推的是不是一个合法的前缀"。
    #   ③a 合法推进：sha(当前前 baseline.lines 行) == baseline.head_sha16 且 cur.lines >= baseline.lines；
    #       相等且 sha 相同 ⇒ no-op（不写盘、返回 0，但仍走判据，别让推进口变成判据的旁路）。
    #   ③b 洗白推进：行数变少或前缀 sha 变了 ⇒ rc=3 BASELINE-REWRITE-ATTEMPT，
    #       **一个字节都不许写基线文件**（洞的本体就是它写了）。
    if "--update-baseline" in sys.argv:
        _b_lines = int(bl.get("lines") or 0)
        _b_head = bl.get("head_sha16")
        _cur_prefix = prefix_sha16(lines_b, _b_lines) if _b_lines else None
        if cur["lines"] < _b_lines:
            print(f"CLAIMS-GUARD: BASELINE-REWRITE-ATTEMPT 拒绝推进：历史已被改写"
                  f"（期望 {_b_lines} 行 实得 {cur['lines']} 行，行数变少）"
                  f"⇒ 先查谁改了历史；基线文件一个字节都没写；rc=3", file=sys.stderr)
            return 3
        if _b_head and _cur_prefix != _b_head:
            print(f"CLAIMS-GUARD: BASELINE-REWRITE-ATTEMPT 拒绝推进：历史已被改写"
                  f"（前 {_b_lines} 行期望 head_sha16 {_b_head} 实得 {_cur_prefix}）"
                  f"⇒ 先查谁改了历史；基线文件一个字节都没写；rc=3", file=sys.stderr)
            return 3
        if cur["lines"] == _b_lines:
            if not q:
                print(f"claims-guard: 基线无需推进（行数={_b_lines} 与前缀 sha 均未变，"
                      f"head_sha16={_b_head}）—— 未写盘")
        else:
            _n_new = cur["lines"] - _b_lines
            bl = write_baseline(cur["lines"], prefix_sha16(lines_b, cur["lines"]),
                                "--update-baseline 手动推进（须写理由）："
                                f"{_b_lines}→{cur['lines']} 行，前 {_b_lines} 行前缀未变",
                                whole_sha16=cur["sha256"])
            if not q:
                print(f"claims-guard: 基线已推进 lines={bl['lines']} head_sha16={bl['head_sha16']}"
                      f"（新增 {_n_new} 行转历史；前 {_b_lines} 行逐字未变已核）")

    base_lines = int(bl.get("lines") or 0)
    head_ok = bl.get("head_sha16")

    # ── 判 1：行被削 ──
    if cur["lines"] < base_lines:
        print(f"CLAIMS-GUARD: DEGRADED 行数跌破基线 {base_lines} → {cur['lines']}（历史行被削）",
              file=sys.stderr)
        return 1

    # ── 判 2：前缀 sha 不符 ⇒ 基线被改写（**不继续判 A/B/C**，也不许当成"没有新行"）──
    cur_head = prefix_sha16(lines_b, base_lines)
    if head_ok and cur_head != head_ok:
        print(f"CLAIMS-GUARD: BASELINE-REWRITTEN 基线被改写"
              f"（前 {base_lines} 行 head_sha16 {head_ok} → {cur_head}）"
              f"⇒ 历史既被替换，A/B/C 无从谈起；rc=3", file=sys.stderr)
        return 3

    n0 = min(base_lines, len(rows))
    hist, new = rows[:n0], rows[n0:]
    if not base_lines and prev and prev.get("lines", 0) > cur["lines"]:
        print(f"CLAIMS-GUARD: DEGRADED 行数下降 {prev['lines']} → {cur['lines']}", file=sys.stderr)
        return 1

    # ---- 历史统计（只报，不判红）----
    hist_no_author = sum(1 for r in hist if not r.get("author"))
    hist_forms = _forms_per_seat(mod, seat_idx, hist)
    hist_dual = {c: sorted(v) for c, v in hist_forms.items() if len(v) > 1}
    if do_stats or not q:
        print(f"[历史] 基线内 {len(hist)} 行：无 author {hist_no_author} ｜ "
              f"双写法 seat {len(hist_dual)} 个 {list(hist_dual)[:4]}")
        print(f"[新行] 基线之后 {len(new)} 行（只判这些）")

    # ---- 只判新行 ----
    for i, r in enumerate(new):
        lineno = n0 + i + 1
        tag = r.get("id") or r.get("subject") or "?"
        a = r.get("author")
        if not a:
            viol.append(f"L{lineno} {tag}: E_CLAIM_NO_AUTHOR（author 必填）")
            continue
        seats = mod.resolve_seat(str(a), seat_idx)
        if not seats:
            viol.append(f"L{lineno} {tag}: E_CLAIM_AUTHOR_UNKNOWN（author={a!r} 归一不到任何 seat）")
            continue
        if len(seats) > 1:
            # 一个 author 值对多个 seat ⇒ 不许静默取第一个（陈方思硬要求 3）
            viol.append(f"L{lineno} {tag}: E_CLAIM_AUTHOR_AMBIGUOUS（author={a!r} → {seats}）")
            continue
        st = seats[0]
        forms = hist_forms.get(st, set())
        if forms and str(a) not in forms:
            viol.append(f"L{lineno} {tag}: E_CLAIM_AUTHOR_INCONSISTENT"
                        f"（seat {st} 既有写法 {sorted(forms)}，本行用 {a!r}）")

    if viol:
        print(f"CLAIMS-GUARD: FIELD-VIOLATION {len(viol)} 项（只判基线之后的新行）", file=sys.stderr)
        for v in viol[:20]:
            print("  " + v, file=sys.stderr)
        if len(viol) > 20:
            print(f"  …另有 {len(viol) - 20} 项", file=sys.stderr)
        return 3
    if bad:
        print("CLAIMS-GUARD: DEGRADED " + "；".join(bad), file=sys.stderr)
        return 1
    if not q:
        print(f"claims-guard: ok lines={cur['lines']} sha={cur['sha256']}｜新行 {len(new)} 行字段合规")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
