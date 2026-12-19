#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据（本件内的 `git show HEAD:` 都在多行字符串里 = 夹具/文档，扫出来的类别是 embedded_source）

判据：基线门槛（lint-baseline-not-now.py）必须真能红 —— 不是只写了个脚本。

来由（陈方弦 2026-11-28 15:41，§9.74）：
  「**修一件的时候必须问一句『这一类还有几件』。一条判据如果只写进那一件的代码，
    它就还没成为判据，只是那一件的注释。**」
  他实测：我修了 0661 那一件，全仓还有 8 件把"某个过去的版本"写成 HEAD。

四阶（夹具全部在临时目录里造，不碰真仓）：
  ① 造一个用 `git show HEAD:` 取基线的判据件 ⇒ R1 必须红（E_BASELINE_IS_NOW）
  ② 造一个用分支名取基线的判据件 ⇒ R2 必须红（E_BASELINE_NOT_PINNED）
  ③ 造一个钉了 sha 但没做双向断言的判据件 ⇒ R3 必须红（E_BASELINE_ONE_WAY）；
     给它加上 `assert_baseline_is_broken(` ⇒ 必须变绿（放行正例，不误伤按规矩写的人）
  ④ 真仓实跑 ⇒ 零违例；mutation 关掉 R1 ⇒ ① 的夹具必须重新变绿
     （证明 ① 的红是被规则判出来的，不是被"文件长得像判据件"判出来的）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
LINT = os.path.join(BASE, "tools", "lint-baseline-not-now.py")
OK = FAIL = 0

FIX_HEAD = '''import subprocess
from _judge_baseline import baseline_src

    # 基线机器（有 baseline_src 钉 sha）里又用 HEAD 取内容 ⇒ R1
    _now = subprocess.run(["git", "show", "HEAD:tools/x.py"], capture_output=True, text=True).stdout
    base, sha = baseline_src("tools/x.py", "1dd2df03")
    return base
'''

FIX_FOSSIL = '''def main():
    pre = "abc12345"
    ck("一阶 坏实现必红：HEAD 版没有这个断面", pre, "")
    return pre
'''

FIX_FOSSIL_EXEMPT = '''def main():
    pre = "abc12345"
    ck("一阶 坏实现必红：修复前那一版没有这个断面（基线 sha 钉死，与 HEAD 无关）", pre, "")
    return pre
'''

FIX_HEAD_AS_ARG = '''import subprocess
def main():
    rc = subprocess.run(["python3", "tools/task-commits.py", "--commit", "HEAD"], check=False)
    return rc
'''

FIX_BRANCH = '''import subprocess
def main():
    src = subprocess.run(["git", "show", "main:tools/x.py"], capture_output=True, text=True).stdout
    return src
'''

FIX_ONEWAY = '''from _judge_baseline import baseline_src
def main():
    base, sha = baseline_src("tools/x.py", "1dd2df03")
    ok = "marker" in base
    return ok
'''

FIX_TWOWAY = '''from _judge_baseline import baseline_src, assert_baseline_is_broken
def main():
    base, sha = baseline_src("tools/x.py", "1dd2df03")
    cur = open("tools/x.py").read()
    probs = assert_baseline_is_broken(base, cur, "marker")
    return probs
'''


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def run_lint(path, lint_path=None):
    r = subprocess.run([PY, lint_path or LINT, "--json", "--path", path],
                       capture_output=True, text=True, timeout=180)
    try:
        d = json.loads(r.stdout)
    except Exception:
        d = {"raw": (r.stdout or r.stderr)[:400], "violations": -1, "files": {}}
    return r.returncode, d


FIX_EXIST_MEASURED = """import subprocess
from _judge_baseline import baseline_src
def sh(a):
    return subprocess.run(a, capture_output=True, text=True).stdout
measured_at = "2026-11-28T20:00:00+08:00"
base, sha = baseline_src("tools/x.py", "1dd2df03")
n = sh(["git", "show", "HEAD:tools/task-update.py"])
assert len(n) > 0
"""

FIX_EXIST_NO_MEASURED = """import subprocess
from _judge_baseline import baseline_src
def sh(a):
    return subprocess.run(a, capture_output=True, text=True).stdout
base, sha = baseline_src("tools/x.py", "1dd2df03")
n = sh(["git", "show", "HEAD:tools/task-update.py"])
assert len(n) > 0
"""

FIX_COMPARE_MEASURED = """import subprocess
from _judge_baseline import baseline_src
def sh(a):
    return subprocess.run(a, capture_output=True, text=True).stdout
measured_at = "2026-11-28T20:00:00+08:00"
base, sha = baseline_src("tools/x.py", "1dd2df03")
old = sh(["git", "show", "HEAD:tools/task-update.py"])
new = open("tools/task-update.py", encoding="utf-8").read()
assert old == new
"""


def write_fixture(d, name, body):
    p = os.path.join(d, name)
    open(p, "w", encoding="utf-8").write(body)
    return p


def main():
    global OK, FAIL
    d = tempfile.mkdtemp(prefix="lintbase-")
    try:
        print("[① `git show HEAD:` 取基线 ⇒ R1 必红]")
        write_fixture(d, "_test-fix1.py", FIX_HEAD)
        rc, j = run_lint(d)
        ck("①-1 rc=1", rc == 1, rc)
        ck("①-2 命中 E_BASELINE_IS_NOW",
           any(v["code"] == "E_BASELINE_IS_NOW" for vs in (j.get("files") or {}).values() for v in vs),
           (j.get("files") or j.get("raw")))

        print("\n[② 用分支名取基线 ⇒ R2 必红]")
        d2 = tempfile.mkdtemp(prefix="lintbase2-")
        try:
            write_fixture(d2, "_test-fix2.py", FIX_BRANCH)
            rc2, j2 = run_lint(d2)
            ck("②-1 命中 E_BASELINE_NOT_PINNED",
               any(v["code"] == "E_BASELINE_NOT_PINNED" for vs in (j2.get("files") or {}).values() for v in vs),
               (j2.get("files") or j2.get("raw")))
        finally:
            shutil.rmtree(d2, ignore_errors=True)

        print("\n[③ 钉了 sha 但没做双向断言 ⇒ R3 必红；补上 ⇒ 必绿]")
        d3 = tempfile.mkdtemp(prefix="lintbase3-")
        try:
            write_fixture(d3, "_test-fix3.py", FIX_ONEWAY)
            rc3, j3 = run_lint(d3)
            ck("③-1 命中 E_BASELINE_ONE_WAY",
               any(v["code"] == "E_BASELINE_ONE_WAY" for vs in (j3.get("files") or {}).values() for v in vs),
               (j3.get("files") or j3.get("raw")))
            os.unlink(os.path.join(d3, "_test-fix3.py"))
            write_fixture(d3, "_test-fix3.py", FIX_TWOWAY)
            rc3b, j3b = run_lint(d3)
            ck("③-2 放行正例：补上双向断言后零违例（不误伤按规矩写的人）",
               j3b.get("violations") == 0, j3b.get("files"))
        finally:
            shutil.rmtree(d3, ignore_errors=True)

        print("\n[⑤ 名字里的化石（陈方弦 2026-11-28 16:25 §六）：文案写 HEAD 版 ⇒ R4 必红]")
        d5 = tempfile.mkdtemp(prefix="lintbase5-")
        try:
            write_fixture(d5, "_test-fix5.py", FIX_FOSSIL)
            rc6, j6 = run_lint(d5)
            ck("⑤-1 断言名里称 HEAD 而值是钉死 sha ⇒ 命中 E_NAME_IS_FOSSIL",
               any(v["code"] == "E_NAME_IS_FOSSIL" for vs in (j6.get("files") or {}).values() for v in vs),
               (j6.get("files") or j6.get("raw")))
            os.unlink(os.path.join(d5, "_test-fix5.py"))
            write_fixture(d5, "_test-fix5.py", FIX_FOSSIL_EXEMPT)
            rc7, j7 = run_lint(d5)
            ck("⑤-2 放行正例：文案已写明『修复前那一版…与 HEAD 无关』⇒ 零违例（不误伤讲清历史的人）",
               j7.get("violations") == 0, j7.get("files"))
            os.unlink(os.path.join(d5, "_test-fix5.py"))
            write_fixture(d5, "_test-fix5.py", FIX_HEAD_AS_ARG)
            rc8, j8 = run_lint(d5)
            ck("⑤-3 反例：`--commit HEAD` 是**被测入参**不是基线 ⇒ 不许报 R1（收窄规则的自证）",
               not any(v["code"] == "E_BASELINE_IS_NOW" for vs in (j8.get("files") or {}).values() for v in vs),
               (j8.get("files") or j8.get("raw")))
        finally:
            shutil.rmtree(d5, ignore_errors=True)

        print("\n[④ mutation 关掉 R1 ⇒ ① 的夹具必须重新变绿]")
        # ★★ 陈方弦 2026-11-28 20:03 §二：**"零违例"这句断言的作者，把别人的工作进度当成了自己的判据状态。**
        #   一个**未跟踪**（`??`）的件就能把本件判红 ⇒ 红的归因永远二合一（判据坏了 / 仓里来新东西）。
        #   ⇒ 拆成两扇门：自检件只断言"自己的判据对不对"；**仓库状态单独出报（有分母、measured_at、允许红）**。
        rc4, j4 = run_lint(os.path.join(BASE, "tools"))
        _repo = {"measured_at": j4.get("measured_at"), "scanned": j4.get("scanned"),
                 "violations": j4.get("violations"), "files": j4.get("files")}
        print("  [仓库状态·不参与绿红] 判据件 %s 个｜违例 %s 条｜measured_at=%s"
              % (_repo["scanned"], _repo["violations"], _repo["measured_at"]))
        for _f, _vs in (_repo["files"] or {}).items():
            _tracked = subprocess.run(["git", "-C", BASE, "ls-files", "--error-unmatch", _f],
                                      capture_output=True, text=True).returncode == 0
            print("     %s %s：%s" % ("已跟踪" if _tracked else "**未跟踪(?)**", _f,
                                      [v.get("code") for v in _vs]))
        # ★★★ 陈方弦 20:26 §二/§三/§四：三处判红，逐处做负控（规则立得对 ≠ 落地用对了方法）
        import tempfile as _tf
        _d = _tf.mkdtemp(prefix="existence-axis-")
        # ★★★ 陈方弦 20:26 §二/§三/§四：三处判红，逐处做负控。
        #   ★ 夹具必须带基线机器（baseline_src / BASELINE_REV）—— 否则 R1 的门根本不开，
        #     三条负控会全部"绿"得毫无意义（我第一版就是这样：空列表让 ⑩-2 假绿）。
        _PRE = ("import subprocess\n"
                "from _judge_baseline import baseline_src\n"
                "def sh(a):\n"
                "    return subprocess.run(a, capture_output=True, text=True).stdout\n"
                "base, sha = baseline_src('tools/x.py', '1dd2df03')\n")
        _f = write_fixture(_d, "_test-x-content-in.py",
                           _PRE +
                           "measured_at = '2026-11-29T03:45:00+08:00'\n"
                           # ★ 豁免标记必须与 HEAD 出现在**同一行**（行级豁免，不是段级 —— 我第一版写在前一行，
                           #   跑了一遍才看清它不生效：标记在上一行时那一行照旧判红）
                           "head = sh(['git', 'show', 'HEAD:tools/task-update.py'])\n"  # LINT-FIXTURE-EXEMPT: 夹具字符串（写给临时目录的被测件），不是本件在取 HEAD
                           "assert 'def emit_result' in head\n")
        def _codes_of(j, p):
            """只看某个夹具件自己的码 —— 同一目录里其它夹具的红不许串进来
            （我第一版把全目录的码收在一起 ⇒ ⑩-2 被 ⑩-1 的红污染成"必红"）。"""
            key = os.path.basename(p)
            for f, vs in (j.get("files") or {}).items():
                if os.path.basename(f) == key:
                    return [v["code"] for v in vs]
            return []
        _rc, _j = run_lint(_d)
        _codes = _codes_of(_j, _f)
        ck("⑩-1 内容谓词（`in`）用 HEAD 内容 ⇒ **必须报 R1**（改前 `in ` 在 EXISTENCE_RE 里 ⇒ 免 R1）",
           "E_BASELINE_IS_NOW" in _codes, _codes)
        _f2 = write_fixture(_d, "_test-y-exist-ok.py",
                            _PRE +
                            "measured_at = '2026-11-29T03:45:00+08:00'\n"
                            "# object=@HEAD\n"
                            "n = sh(['git', 'show', 'HEAD:tools/task-update.py'])\n"
                            "assert len(n) > 0\n")
        _rc2, _j2 = run_lint(_d)
        _c2 = _codes_of(_j2, _f2)
        ck("⑩-2 对象轴（len）+ measured_at + @HEAD ⇒ 不报 R1/R6（且本夹具确实进了判定：非空判过）",
           not _c2 and any((it.get("kind") or "").startswith("existence")
                           for it in (_j2.get("classified") or [])),
           (_c2, [it.get("kind") for it in (_j2.get("classified") or [])]))
        _f3 = write_fixture(_d, "_test-z-exist-noobj.py",
                            _PRE +
                            "measured_at = '2026-11-29T03:45:00+08:00'\n"
                            "n = sh(['git', 'show', 'HEAD:tools/task-update.py'])\n"
                            "assert len(n) > 0\n")
        _rc3, _j3 = run_lint(_d)
        _c3 = _codes_of(_j3, _f3)
        ck("⑩-3 只有 measured_at、没有对象版本 ⇒ E_EXISTENCE_NO_OBJECT_VERSION（两个读数无法互认）",
           "E_EXISTENCE_NO_OBJECT_VERSION" in _c3, _c3)
        for _p in (_f, _f2, _f3):
            try:
                os.remove(_p)
            except OSError:
                pass

        # ⑪ 存在性断言的**红**必须有独立出口（他 20:26 §五，本夜第四次「情况分支 > 码分支」）
        import subprocess as _sp
        _e1 = _sp.run([PY, LINT, "--exists", "tools/task-update.py"], capture_output=True, text=True)
        _j1 = json.loads(_e1.stdout or "{}")
        ck("⑪-1 对象在 ⇒ rc=0，且四件套齐（值/单位外的 object_version + measured_at）",
           _e1.returncode == 0 and _j1.get("object_version") and _j1.get("measured_at"), _j1)
        _e2 = _sp.run([PY, LINT, "--exists", "tools/绝对没有这个文件.py"], capture_output=True, text=True)
        _j2 = json.loads(_e2.stdout or "{}")
        ck("⑪-2 对象不在 ⇒ rc=**3** 且码是 E_EXISTENCE_FALSE（不是 rc=1）",
           _e2.returncode == 3 and _j2.get("code") == "E_EXISTENCE_FALSE", (_e2.returncode, _j2))
        ck("⑪-3 两个出口不同码：结论级红(3) ≠ 判据自身坏(1) —— 『它不在』不许被读成『我的件坏了』",
           _e2.returncode != 1, _e2.returncode)
        # 真的"取不到仓"：把本件复制到**非 git 目录**里跑（ROOT 由 __file__ 派生 ⇒ 那里不是仓）
        _nr = tempfile.mkdtemp(prefix="nonrepo-")
        import shutil as _sh
        _copy = os.path.join(_nr, "lint_copy.py")
        _sh.copy(LINT, _copy)
        for _dep in ("usage_rc.py",):
            _src = os.path.join(BASE, "tools", _dep)
            if os.path.exists(_src):
                _sh.copy(_src, os.path.join(_nr, _dep))
        _e3 = _sp.run([PY, _copy, "--exists", "x"], capture_output=True, text=True, cwd=_nr,
                      env=dict(os.environ, LINT_BASELINE_ROOT=_nr))
        ck("⑪-4 取不到仓 ⇒ rc=2 cannot_judge（第三种出口，不许并进 0/1/3）",
           _e3.returncode == 2, _e3.returncode)

        # ★★ 陈方弦 20:17 §二（读数陷阱）：分类行必须给**三个数 + 单位**，
        #   否则「各类之和 ≠ 件数」会被读成算错（实测 127+2=129 vs 113 件）。
        #   判据（他给的）：**没有单位的数会被加错分母。**
        _cls = j4.get("classification") or {}
        _sum3 = (_cls.get("purpose_total") == _cls.get("by_kind_sum", 0) + _cls.get("negative_control", 0))
        ck("④-4 分类三数自洽：用途总数 == 各类之和 + 负控（156 == 154 + 2）", _sum3, _cls)
        ck("④-5 两个单位都在，且**不同名**（处=用途 / 件=判据件）",
           "处" in str(_cls.get("unit")) and _cls.get("files_unit") == "件", _cls)
        ck("④-6 关系被明说（相等=划分；不等=并列并说清多出来的是什么）",
           _cls.get("relation") in ("划分",) or "并列" in str(_cls.get("relation")), _cls.get("relation"))
        ck("④-1 仓库状态被**报出来**（分母+measured_at 都在，且允许它红）",
           bool(_repo["measured_at"]) and isinstance(_repo["scanned"], int) and _repo["scanned"] > 50, _repo)
        src = open(LINT, encoding="utf-8").read()
        mut = src.replace('"code": "E_BASELINE_IS_NOW"', '"code": "E_R1_MUTATED"', 1)
        ck("④-2 变异确实改到了 R1 分支", mut != src, "")
        mp = os.path.join(BASE, "tools", "_mut-lint-baseline.py")
        open(mp, "w", encoding="utf-8").write(mut)
        try:
            rc5, j5 = run_lint(d, lint_path=mp)
            ck("④-3 把 R1 的规则号改掉后，同一个夹具不再命中 E_BASELINE_IS_NOW（红是被规则判出来的）",
               not any(v["code"] == "E_BASELINE_IS_NOW" for vs in (j5.get("files") or {}).values() for v in vs),
               j5.get("files"))
        finally:
            try:
                os.unlink(mp)
            except OSError:
                pass
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[⑥ mutation 关掉 R4 ⇒ ⑤ 的夹具必须重新变绿（证明 R4 的红是算出来的）]")
    d6 = tempfile.mkdtemp(prefix="lintbase6-")
    try:
        write_fixture(d6, "_test-fix6.py", FIX_FOSSIL)
        src4 = open(LINT, encoding="utf-8").read()
        mut4 = src4.replace('"code": "E_NAME_IS_FOSSIL"', '"code": "E_R4_MUTATED"', 1)
        ck("⑥-1 变异确实改到了 R4 分支（规则号被改名）", mut4 != src4, "")
        mp4 = os.path.join(BASE, "tools", "_mut-lint-fossil.py")
        open(mp4, "w", encoding="utf-8").write(mut4)
        try:
            rc9, j9 = run_lint(d6, lint_path=mp4)
            # ★ 陈方弦 §四：**关掉 R4 之后必须同时确认"别的规则没有替它红"** ——
            #   否则"变绿"可能只是红挪了位置，而不是红真的消失了。
            _codes_mut = sorted(v.get("code") for vs in (j9.get("files") or {}).values() for v in vs)
            # 变异只是把 R4 的**规则号改名**（红还在，但不再叫 E_NAME_IS_FOSSIL）⇒
            # 正确的断言是：**别的规则没有替它红**，即违例集合只含变异后的那个码。
            ck("⑥-3 关掉 R4 后，别的规则未替它红（违例集合只含变异码，不含 R1/R2/R3/R5）",
               _codes_mut == ["E_R4_MUTATED"], _codes_mut)
            ck("⑥-2 关掉 R4 后同一夹具不再命中 E_NAME_IS_FOSSIL",
               not any(v["code"] == "E_NAME_IS_FOSSIL" for vs in (j9.get("files") or {}).values() for v in vs),
               j9.get("files"))
        finally:
            try:
                os.unlink(mp4)
            except OSError:
                pass
    finally:
        shutil.rmtree(d6, ignore_errors=True)

    print("\n[⑨ 语义收窄（陈方弦 §三）：HEAD 被「拿去问存在性」不是基线；但必须带 measured_at]")
    d9 = tempfile.mkdtemp(prefix="lintbase9-")
    try:
        write_fixture(d9, "_test-fix9a.py", FIX_EXIST_MEASURED)
        rc9a, j9a = run_lint(d9)
        _c9a = [v.get("code") for vs in (j9a.get("files") or {}).values() for v in vs]
        ck("⑨-1 存在性用法 + measured_at ⇒ 不报 R1/R6（这是今晚那 1 条误报的形态）",
           "E_BASELINE_IS_NOW" not in _c9a and "E_EXISTENCE_NO_MEASURED_AT" not in _c9a, _c9a)
        write_fixture(d9, "_test-fix9a.py", FIX_EXIST_NO_MEASURED)
        rc9b, j9b = run_lint(d9)
        _c9b = [v.get("code") for vs in (j9b.get("files") or {}).values() for v in vs]
        ck("⑨-2 存在性用法但**没有** measured_at ⇒ R6 红（HEAD 会动，答案会自己过期）",
           "E_EXISTENCE_NO_MEASURED_AT" in _c9b, _c9b)
        ck("⑨-3 此时也不许退化成 R1（两种病要分开报，否则修法不同）",
           "E_BASELINE_IS_NOW" not in _c9b, _c9b)
        write_fixture(d9, "_test-fix9a.py", FIX_COMPARE_MEASURED)
        rc9c, j9c = run_lint(d9)
        _c9c = [v.get("code") for vs in (j9c.get("files") or {}).values() for v in vs]
        ck("⑨-4 拿去**比较**（== 两版本）即便带 measured_at 也仍是 R1（比较就是基线）",
           "E_BASELINE_IS_NOW" in _c9c, _c9c)
    finally:
        shutil.rmtree(d9, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
