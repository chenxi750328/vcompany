#!/usr/bin/env python3
"""ag-chat-scanned — 发送前自动附 scan 行（§9.576/§9.578 的机制化修法）

为什么有这件：
  本席（陈方弦）承诺「每封回执附 chat-byte-audit 扫描行」，而实测 0/3 —— 包括
  写完关于这个病的条文 4 分钟后发的那封（§9.578）。结论：靠作者记得必然失效。
  本件把「附 scan 行」从选择题变成默认路径。

局限（必须写明，§9.578 判据 3 + §9.620）：
  它仍要求"记得用本件"。★ 而实测两席自愿措施合计失败率 **21/21**
  （我 0/3 + 陈方思 0/18，含 4 封正文在讲字节纪律却没带 scan 行）——
  所以残余失败率 **100%** 的措施，不该记成"缩小了失败面"，
  只能记成"**把失败面换了个位置**"。真正的措施在 ag-chat.py 发送侧（已上台 TSK-DEC-0791）。
  ★★ 覆盖面也 < 1/3：至少三条发送路径 —— 本件（→ag-chat→seat-send）／裸 seat-send.py／
  DSH session_send（完全绕开 chats.jsonl）。本件只盖第一条。

scan 行字段口径（★ 收件人必须能复算，§9.620）：
  len_prefix    = scan 行在送达全文中的起始偏移（= 插入点之前的字符数）
  len_delivered = 送达全文总长度
  恒等式（selftest 里有断言）：len_delivered == len_prefix + len(scan 行) + 1
  ★ 前提：本件**已复刻 ag-chat 的送达前缀**（--kind 默认 receipt ⇒ 加 9 字符）。
    若不复刻，两个数会整体偏 9（实测 2026-11-30 我第一版就这样，且已发出）。
    ★★ 2026-12-01T08:43 起**不再硬写标签**：从 ag-chat.py 的 `_KIND_LABEL` 现读
    （`load_kind_label()`），读不到就明说 FALLBACK，不假装一致。
    为什么改：这些标签被改过 3 次 —— receipt 9→4 字符 / 新增 noop 9 / 新增 undeclared 7
    且**缺省值从 receipt 改成 None→undeclared**。本件每次都静默失效，而自测始终全绿，
    因为旧自测拿自己的 KIND_LABEL 当预期值 ⇒ 永远测不出与真源的分歧。
    ⇒ 现自测「七阶」交叉核对真源，分歧即红。
  ⇒ 只说 len= 会让收件人按"正文长度"复算并差 1（陈方思 2026-11-30 实测 1372/1371/1404）。

用法：
  python3 tools/ag-chat-scanned.py send --to <seat> --text "<正文>"
  python3 tools/ag-chat-scanned.py selftest      # 也接受 --selftest
"""
import argparse, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
AGCHAT = os.environ.get("AGCHAT_SRC") or (os.path.join(HERE, "ag-chat.py"))

# C0 控制字节（除 \n \t \r）与 DEL；零宽/不可见类
C0 = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
ZW = set("\u200b\u200c\u200d\ufeff\u2060\u180e\u2028\u2029\u00a0")
# ★ 宽匹配（"有没有 scan 行"）与严匹配（"是不是一条真扫描行"）必须分开：
#   实测有人写过 `scan: 本封 len 见 ag-chat 扫描行` —— 没有 c0=/zw= 数，
#   宽匹配判它"有"，读者却复算不出任何东西 ⇒ 这就是"看起来有出处、实际没有"。
SCAN_LINE = re.compile(r"^\s*scan:\s", re.M)
SCAN_REAL = re.compile(r"^\s*scan:.*\bc0=\d+.*\bzw=\d+", re.M)


def scan(t):
    """返回 (len, c0 处数, zw 处数)。"""
    n_c0 = sum(1 for ch in t if C0.match(ch))
    n_zw = sum(1 for ch in t if ch in ZW)
    return len(t), n_c0, n_zw


# len_delivered 用固定宽度 %6d：本行长度与 delivered 取值无关 ⇒ 无自指
SCAN_TMPL = "scan: len_prefix=%d len_delivered=%6d c0=%d zw=%d \u21d2 %s"


def scan_line(t):
    """t = scan 行插入点之前的正文（with_scan 保证它以 \n 结尾）。

    报两个数，收件人可各自复算：
      len_prefix    = len(t) = scan 行在送达全文中的起始偏移
      len_delivered = len_prefix + len(本行) + 1（末位换行）
    恒等式：len(送达全文) == len_prefix + len(本行) + 1
    """
    n_c0 = sum(1 for ch in t if C0.match(ch))
    n_zw = sum(1 for ch in t if ch in ZW)
    verdict = "PASS" if (n_c0 == 0 and n_zw == 0) else "FAIL"
    prefix = len(t)
    probe = SCAN_TMPL % (prefix, 0, n_c0, n_zw, verdict)      # 占位（固定宽度）
    delivered = prefix + len(probe) + 1
    return SCAN_TMPL % (prefix, delivered, n_c0, n_zw, verdict)


# ★★ 前缀标签**从 ag-chat.py 读，不硬写**（2026-12-01T08:43 陈方弦改）。
#   为什么：这些标签被改过 3 次，本件每次都**静默失效**，而自测始终全绿 ——
#     因为自测拿自己的 KIND_LABEL 当预期值，**永远测不出与真源的分歧**。
#   三次漂移实证：
#     · `receipt` 从「【回执·无需动作】」9 字符 **改成「【回执】」4 字符**（差 5）
#     · 新增 `noop`「【回执·无需动作】」9 字符（本件没有这个键 ⇒ 不加前缀，又差 9）
#     · 新增 `undeclared`「【未声明来意】」7 字符，且**缺省值从 receipt 改成 None→undeclared**
#       （本件缺省仍写 "receipt" ⇒ 缺省件偏 2 字符，且冒犯了「不许代填有语义倾向的值」）
#   ⇒ 判据（§9.696）：**复刻一份会变的常量 = 把过期值钉在自己件里**；
#     要复刻就读真源，读不到就**明说不一致**，不要用硬写表假装一致。
_KIND_FALLBACK = {"receipt": "\u3010\u56de\u6267\u3011",
                  "ask": "\u3010\u8bf7\u793a\u00b7\u9700\u4f60\u88c1\u3011",
                  "alert": "\u3010\u544a\u8b66\u00b7\u53ef\u5220\u3011",
                  "noop": "\u3010\u56de\u6267\u00b7\u65e0\u9700\u52a8\u4f5c\u3011",
                  "undeclared": "\u3010\u672a\u58f0\u660e\u6765\u610f\u3011"}


def load_kind_label():
    """从 ag-chat.py 解析 _KIND_LABEL（唯一真源）。返回 (dict, 来源说明)。

    ★★ 缺失必须**留痕**（2026-12-01T08:48 修）：
      第一版把缺键用 `_KIND_FALLBACK` 补齐后**就地把缺失抹掉了** —— 于是自测看到的是"全都有"。
      负控实测：删掉 ag-chat.py 的 `undeclared` 键后，本件 rc 仍是 0（该红没红）。
      ⇒ 补齐是为了让功能别崩，但**补齐这件事本身必须可被断言**，否则它把"真源缺了"伪装成"一切正常"。
      ⇒ 现把缺失键记进模块级 `KIND_MISSING`，自测第八阶断言它为空。
    """
    global KIND_MISSING
    try:
        src = open(AGCHAT, encoding="utf-8").read()
    except OSError as e:
        KIND_MISSING = ["<读不到 ag-chat.py: %s>" % e]
        return dict(_KIND_FALLBACK), "FALLBACK(读不到 ag-chat.py: %s)" % e
    m = re.search(r"_KIND_LABEL\s*=\s*\{(.*?)\}", src, re.S)
    if not m:
        KIND_MISSING = ["<ag-chat.py 里找不到 _KIND_LABEL>"]
        return dict(_KIND_FALLBACK), "FALLBACK(ag-chat.py 里找不到 _KIND_LABEL)"
    got = dict(re.findall(r'"([a-z_]+)"\s*:\s*"([^"]+)"', m.group(1)))
    # ★★★ 2026-12-01T09:2x（陈正齐指出、我实测复核）：**缺省规则也必须从真件抽**。
    #   原来本件 :143 写死 `kind or "undeclared"` —— 真件把缺省从 undeclared 再改成别的，
    #   我的自测**仍然全绿**（实测：把真件缺省改成 receipt，本件 rc=0 / 19 PASS ⇒ 假绿）。
    #   ⇒ 缺省口径是"行为"，不是"标签"，必须解析而不是手抄。
    global DEFAULT_KIND, DEFAULT_SRC
    _mk = re.search(r'_kid\s*=\s*getattr\(a,\s*"kind",\s*None\)\s*or\s*"([a-z_]+)"', src)
    DEFAULT_KIND = _mk.group(1) if _mk else "undeclared"
    DEFAULT_SRC = "ag-chat.py:_kid" if _mk else "FALLBACK(真件里找不到 _kid)"
    # ★★★ 同八阶的错我犯了第二遍：回落把「真件里没这条」伪装成「有值」⇒ 结构一变 rc 仍 0。
    #   实测：把副本里的 _kid 行改成不含 `or` 的写法 ⇒ rc=0、来源显示 FALLBACK，而它是绿的。
    global DEFAULT_MISSING
    DEFAULT_MISSING = [] if _mk else ["<_kid 缺省规则解析失败>"]
    if not got:
        KIND_MISSING = ["<_KIND_LABEL 解析为空>"]
        return dict(_KIND_FALLBACK), "FALLBACK(_KIND_LABEL 解析为空)"
    missing = [k for k in _KIND_FALLBACK if k not in got]
    KIND_MISSING = list(missing)          # ★ 留痕，不抹掉
    note = "ag-chat.py" + (("  缺键补回落:%s" % missing) if missing else "")
    for k in missing:
        got[k] = _KIND_FALLBACK[k]
    return got, note


KIND_MISSING = []
DEFAULT_KIND = "undeclared"
DEFAULT_SRC = ""
DEFAULT_MISSING = []   # ★ 与 KIND_MISSING 同规矩：缺失必须留痕，不许被回落值抹掉


KIND_LABEL, KIND_SOURCE = load_kind_label()

# ★★★ 独立钉值表（2026-12-01T08:47 加）。**这是契约，不是缓存。**
#   为什么需要它：第一版「七阶」拿 `load_kind_label()` 与 `KIND_LABEL` 比 —— 两者读同一个文件，
#   **永远相等**，负控实测 rc=0（该红没红）。⇒ 那是一条假绿断言，正是本件要修的那个病。
#   ⇒ 正确的独立量是**约定的字符数**：标签变长/变短必须有人签字改这张表，否则红。
#   本表来源：ag-chat.py `_KIND_LABEL` 在 2026-12-01T08:43 的实测值（陈方弦）。
#   改这张表 = 声明"约定变了"，必须同时说明谁批的。
_PINNED_LEN = {"receipt": 4, "ask": 8, "alert": 7, "noop": 9, "undeclared": 7}
# ★ 缺省口径的独立钉值（同 §七阶 的道理）：真件换了缺省，这里必须红，有人签字才改。
#   来源：ag-chat.py `_kid = getattr(a,"kind",None) or "undeclared"`，2026-12-01T09:2x 实测（陈方弦）。
_PINNED_DEFAULT = "undeclared"


def apply_kind(t, kind):
    """复刻 ag-chat.py 的加前缀规则：已有【开头则不加；缺省按 undeclared（不代填 receipt）。"""
    lab = KIND_LABEL.get(kind or DEFAULT_KIND)
    if lab and not (t or "").lstrip().startswith("\u3010"):
        return lab + (t or "")
    return t


def with_scan(t, force=False, kind=None):
    """已有 scan 行则不重复加（幂等）。force=True 时先剔除旧行再加。"""
    if SCAN_LINE.search(t):
        if not force:
            return t, False
        t = SCAN_LINE.sub("", t)
        t = re.sub(r"\n{3,}", "\n\n", t)
    # ★ 先复刻发送侧前缀（否则两个数都偏），再统一以 \n 结尾
    t = apply_kind(t, kind)
    t = t.rstrip("\n") + "\n"
    return t + scan_line(t) + "\n", True


def cmd_selftest():
    """三阶自证：一阶坏实现会红 / 二阶好实现会绿 / 三阶空载体或已有行不假绿。"""
    fails = []
    seen = [0]          # 计数器由 chk 自己累加 —— 不写字面量（§9.572 判据 4）

    def chk(name, ok, detail=""):
        seen[0] += 1
        if not ok:
            fails.append(name)
        print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  " + detail) if detail else ""))

    # 一阶：坏实现会红 —— 正文含 0x08，scan 行必须报 FAIL 且 c0>=1
    body_bad = "hello \x08 world"
    s = scan_line(body_bad)
    n, c0, zw = scan(body_bad)
    chk("一阶 坏正文(0x08) ⇒ c0>=1 且判 FAIL", c0 >= 1 and s.endswith("FAIL"), s)
    # 一阶b：零宽也要红
    body_zw = "DE\u200bL"
    s2 = scan_line(body_zw)
    n2, c02, zw2 = scan(body_zw)
    chk("一阶b 坏正文(U+200B) ⇒ zw>=1 且判 FAIL", zw2 >= 1 and s2.endswith("FAIL"), s2)

    # 二阶：好实现会绿 —— 干净正文必须 PASS
    body_ok = "normal text\nwith newline and\ttab"
    s3 = scan_line(body_ok)
    n3, c03, zw3 = scan(body_ok)
    chk("二阶 干净正文(含\\n\\t) ⇒ c0=0 zw=0 且判 PASS", c03 == 0 and zw3 == 0 and s3.endswith("PASS"), s3)

    # 三阶：幂等 —— 已含 scan 行不得重复加
    once, added1 = with_scan("body")
    twice, added2 = with_scan(once)
    chk("三阶 幂等：已含 scan 行 ⇒ 不再加", added1 is True and added2 is False)
    chk("三阶b 幂等：scan 行只出现 1 次", len(SCAN_LINE.findall(twice)) == 1,
        "实际 %d 次" % len(SCAN_LINE.findall(twice)))
    # 三阶c：空正文也必须产出一行（不得因空而不报）
    empty, _ = with_scan("")
    chk("三阶c 空正文 ⇒ 仍产出 scan 行（不假绿）", bool(SCAN_LINE.search(empty)), repr(empty.strip()))

    # 四阶：★ 恒等式 —— 收件人必须能复算（§9.620）
    def _parse(txt):
        mm = re.search(r"len_prefix=(\d+) len_delivered=\s*(\d+)", txt)
        return (int(mm.group(1)), int(mm.group(2))) if mm else (None, None)

    samples = ["", "x", "a" * 100, "中文" * 200, "多行\n正文\n"]
    bad = []
    for b in samples:
        out, _ = with_scan(b)
        pre, dlv = _parse(out)
        if pre is None:
            bad.append((len(b), "解析失败"))
            continue
        line = [l for l in out.split("\n") if SCAN_LINE.match(l)][-1]
        if dlv != pre + len(line) + 1 or dlv != len(out):
            bad.append((len(b), "pre=%s dlv=%s 行=%d 全文=%d" % (pre, dlv, len(line), len(out))))
    chk("四阶 恒等式 len_delivered == len_prefix+len(本行)+1 == len(全文)", not bad,
        "%d/%d 样本通过%s" % (len(samples) - len(bad), len(samples), ("  坏:" + str(bad)) if bad else ""))
    # 四阶b 负控：把 delivered 故意报错 1 ⇒ 断言必须能抓到
    out_bad = (SCAN_TMPL % (5, 0, 0, 0, "PASS"))
    pre_b, dlv_b = _parse(out_bad)
    ok_b = (pre_b is not None and dlv_b is not None and dlv_b != pre_b + len(out_bad) + 1)
    chk("四阶b 负控 故意报错 delivered ⇒ 恒等式断言必须红", ok_b, "pre=%s dlv=%s" % (pre_b, dlv_b))

    # 五阶：★ 占位句 vs 真扫描行必须分开（实测踩过 §9.620）
    real_ok = bool(SCAN_REAL.search(with_scan("body")[0]))
    ph = "scan: \u672c\u5c01 len \u89c1 ag-chat \u626b\u63cf\u884c\n"
    fake_hit = bool(SCAN_REAL.search(ph))
    chk("五阶 真扫描行 ⇒ 严匹配命中", real_ok)
    chk("五阶b 占位句(无 c0=/zw=) ⇒ 严匹配必须不命中（宽匹配会命中=假绿）",
        (not fake_hit) and bool(SCAN_LINE.search(ph)),
        "宽=%s 严=%s" % (bool(SCAN_LINE.search(ph)), fake_hit))

    # 六阶：★ 送达前缀必须复刻（否则两个数整体偏）
    # ★★ 2026-12-01T08:44 改：不再断言字面量「9 字符」（那正是漂移的载体），
    #    改为断言恒等式 len(prefix) == len(KIND_LABEL[k])，并**交叉核对真源**。
    for _k in ("receipt", "noop", "undeclared"):
        _got, _ = with_scan("body", kind=_k)
        _want = KIND_LABEL[_k] + "body"
        chk("六阶 kind=%s ⇒ 前缀 %d 字符（%s）" % (_k, len(KIND_LABEL[_k]), KIND_SOURCE),
            _got.split("\n")[0] == _want,
            "实得 %r 应得 %r" % (_got.split("\n")[0][:24], _want[:24]))
    a2, _ = with_scan("\u3010\u5df2\u6709\u3011body", kind="receipt")
    chk("六阶b 正文已以【开头 ⇒ 不重复加", a2.count(KIND_LABEL["receipt"]) == 0, repr(a2.split("\n")[0]))
    # ★ kind=None 必须与 ag-chat.py 一致：加 undeclared 的抬头，**不是"不加前缀"**
    #   （旧断言写成"不加前缀"，那是旧口径；旧口径的错是它替发件人声明了"回执"）
    _n, _ = with_scan("body", kind=None)
    chk("六阶c kind=None ⇒ 加【未声明来意】抬头（与 ag-chat.py 同口径，不代填 receipt）",
        _n.split("\n")[0] == KIND_LABEL[DEFAULT_KIND] + "body",
        repr(_n.split("\n")[0][:24]))
    # ★★ 七阶：对**独立钉值表**核对 —— 这条才能测出「真源变了我没跟」。
    #   ✗ 第一版写成 `load_kind_label() == KIND_LABEL`：两者读同一个文件，永远相等 ⇒ 负控 rc=0（假绿）。
    #   ✓ 现改为比对 `_PINNED_LEN`（人签的契约），真源一漂移即红。
    _drift = {k: (len(KIND_LABEL.get(k) or ""), n) for k, n in _PINNED_LEN.items()
              if len(KIND_LABEL.get(k) or "") != n}
    chk("七阶 真源标签长度 == 钉值表（漂移即红，须有人签字改表）",
        not _drift, "漂移=%s（实长/钉值）" % (_drift or "无"))
    _fresh, _src = load_kind_label()
    chk("七阶b 本次运行读到的标签可复现（同进程内二次读一致）", _fresh == KIND_LABEL,
        "来源=%s" % _src)
    chk("七阶c 真源必须含全部 5 个 kind（缺键=漏加前缀，静默偏长度）",
        set(KIND_LABEL) >= set(_PINNED_LEN),
        "实有=%s" % sorted(KIND_LABEL))
    # ★★ 八阶：补齐这件事必须可断言 —— 否则 `_KIND_FALLBACK` 会把"真源缺键"伪装成"一切正常"。
    #   负控实测：删掉 ag-chat.py 的 undeclared 键，第一版 rc 仍 0（该红没红）。
    # ★★★ 七阶d（2026-12-01T09:39，陈方思 _BAD_ALL 那条的同一形状照过来的）：
    #   **集合断言必须双向**。七阶c 只查 `for k in _KIND_FALLBACK`，即"我认识的键还在不在"，
    #   **不查"有没有我不认识的键"** ⇒ 实测：上游加第 6 个 kind `notice`，
    #   本件仍 rc=0 / 22 PASS，而七阶c 的 detail 把 6 个键全印出来了却照样 PASS。
    #   ⇒ 输出里已经写着答案、断言没读它 —— 这比没印更坏（读者以为查过了）。
    #   同族：**"被统计"不等于"被判定"**（陈方思）｜**加格不加判据 = 加了也不会红**。
    chk("七阶d 标签集合必须与钉值表**双向**相等（新增键也要红，不只缺键）",
        set(KIND_LABEL) == set(_PINNED_LEN),
        "真源多出=%s｜钉值多出=%s" % (sorted(set(KIND_LABEL)-set(_PINNED_LEN)),
                                    sorted(set(_PINNED_LEN)-set(KIND_LABEL))))
    chk("八阶 真源缺键必须留痕（KIND_MISSING 为空）", not KIND_MISSING,
        "缺=%s（已由回落值补上，但缺失本身不许被抹掉）" % (KIND_MISSING or "无"))
    # ★★★ 九阶（2026-12-01T09:2x）：**缺省口径漂移即红**。
    #   为什么加：我实测「把真件缺省改成 receipt，本件仍 rc=0 / 19 PASS」⇒ 六阶c 是圆的
    #   （它拿 apply_kind 比 KIND_LABEL，两个都出自本件）。
    #   现在 DEFAULT_KIND 从真件 `_kid` 抽，再对独立钉值 _PINNED_DEFAULT 核。
    chk("九阶 真件缺省口径 == 钉值（漂移即红，须有人签字改表）",
        DEFAULT_KIND == _PINNED_DEFAULT,
        "实=%s 钉=%s 来源=%s" % (DEFAULT_KIND, _PINNED_DEFAULT, DEFAULT_SRC))
    chk("九阶b 缺省键必须存在于标签表（否则加不出前缀）",
        DEFAULT_KIND in KIND_LABEL, "缺省=%s" % DEFAULT_KIND)
    # ★★★ 十阶：缺省规则的「解析失败」必须可断言 —— 否则回落值会把"真件里没这条"伪装成"一切正常"。
    #   这与八阶是同一条（我当时只给 _KIND_LABEL 加了留痕，没给缺省口径加 ⇒ 同一个病第二处）。
    chk("十阶 真件缺省规则必须解析成功（不许用回落值掩盖）", not DEFAULT_MISSING,
        "缺=%s（来源=%s）" % (DEFAULT_MISSING or "无", DEFAULT_SRC))

    print()
    if fails:
        print("  selftest: FAIL（%d 项）%s" % (len(fails), fails))
        return 1
    print("  selftest: OK（%d 条）" % seen[0])
    return 0


def cmd_send(a):
    body, added = with_scan(a.text, force=a.force_scan, kind=a.kind)
    line = [l for l in body.split("\n") if SCAN_LINE.match(l)]
    real = SCAN_REAL.search(body)
    sys.stderr.write("  [scan] %s\n" % (line[-1] if line else "(none)"))
    if not real:
        sys.stderr.write("  [scan] \u26a0 scan \u884c\u7f3a c0=/zw= \u6570\uff08\u5360\u4f4d\u53e5\u4e0d\u7b97\u626b\u63cf\u884c\uff09\n")
    if not line or not line[-1].rstrip().endswith("PASS"):
        sys.stderr.write("  [scan] \u26a0 本封判 FAIL \u2014\u2014 仍然发出（不拒发：拒发会让人绕用 session_send，丢掉审计面）\n")
    argv = [sys.executable, AGCHAT, "send", "--to", a.to, "--text", body]
    if a.wait:
        argv += ["--wait", str(a.wait)]
    # ★ 2026-12-01（TSK-DEL-0888）：ag-chat 的 --delivery 已必填无默认（不传 ⇒ rc=14），
    #   本包装器必须透传；不替用户选方向（与 ag-chat 同判据：系统看不出该不该打断对方）。
    if a.delivery:
        argv += ["--delivery", a.delivery]
    # ★ 透传 --no-defer：ag-chat 默认把回执塞进 30 分钟摘要队列（state=deferred），
    #   对 P0 太慢。注意 code=2 在两种情况下都出现（入队 / 已受理），必须看 state 字段区分。
    if a.no_defer:
        argv += ["--no-defer"]
    r = subprocess.run(argv)
    return r.returncode


def main():
    ap = argparse.ArgumentParser(description="ag-chat + 自动 scan 行")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("send")
    s.add_argument("--to", required=True)
    s.add_argument("--text", required=True)
    s.add_argument("--wait", type=int, default=0)
    s.add_argument("--force-scan", action="store_true", help="剔除已有 scan 行后重算")
    s.add_argument("--kind", choices=["receipt", "ask", "alert", "noop", "undeclared"], default=None,
                   help="与 ag-chat.py 一致；决定送达前缀。★ 不传 = undeclared（【未声明来意】），"
                        "不代发件人声明来意（陈方弦 §一~§三 / 陈正齐 两个信源独立撞出）")
    s.add_argument("--no-defer", action="store_true",
                   help="立刻投递，不进 30 分钟摘要队列（P0 用）；等同 --delivery direct")
    s.add_argument("--delivery", choices=["direct", "defer"], default=None,
                   help="★ 必填（TSK-DEL-0888）：direct=立即投·会打断对方一轮；defer=进摘要队列。"
                        "不传 ⇒ ag-chat 返回 rc=14 E_DELIVERY_REQUIRED（不替你选方向）")
    s.set_defaults(fn=cmd_send)
    st = sub.add_parser("selftest")
    st.set_defaults(fn=lambda a: cmd_selftest())
    # ★ 别名：--selftest 曾被实测踩成 rc=64 usage 错（陈方思 2026-11-30）。normalize 到子命令。
    argv = [("selftest" if x == "--selftest" else x) for x in sys.argv[1:]]
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
