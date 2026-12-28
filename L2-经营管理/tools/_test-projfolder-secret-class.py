#!/usr/bin/env python3
"""自证：项目文件夹体检的「疑似密钥」必须按**入库状态 + 内容形态**判，不按文件名判（第 65 笔）。

病：原实现 `if any(p in ln for p in _SECRET_PAT): secrets.append(n)` —— 只看文件名。
后果两个方向都错：
  ① **误报**：从未入库、已被 .gitignore 覆盖的本地 `.env`（业界正常做法）被算坏项 ⇒
     项目要冲"规范"只能删掉它，**判据在要求项目干错事**；
     被跟踪的**占位模板** `.env.example`（值全是 ghp_xxx）同样算坏项 ⇒ 逼项目删模板。
  ② **漏报**：文件名不含 .env/secret 但内容是私有钥的件（如 `deploy.py` 里硬编码）根本不进这一格。

修法：真风险 = **入库(tracked)** 且（含真值形态 或 非模板名）；
      没入库 = 「本地密钥（未入库·正常）」提示项，不算坏项；
      模板名 = 「密钥模板（占位）」提示项，但**模板里塞真值照样是坏项**。

阶1 未入库+被忽略+含真值 ⇒ 坏项 0、本地 1（没入库就不是泄漏面）
阶2 已入库的占位模板 ⇒ 坏项 0、模板 1
阶3 ★负控：已入库+含真值 ⇒ **坏项 1**（判据必须还能红，否则我只是把门开大了）
阶4 ★负控：模板名里塞真值 ⇒ 坏项 1（名字不能豁免内容）
阶5 已入库、非模板名、扫不到真值 ⇒ 坏项 1（空输出只能证明没查到，不能证明没有）
阶6 非 git 目录里的 .env ⇒ 本地档，不算坏项（扫不到 git ≠ 有风险）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, "/home/cx/dptest/reviews-site")
import projfolder as pf  # noqa: E402

OK = FAIL = 0
fails = []
REAL = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"   # 形态真、内容是假（不会真被用）


def chk(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ " + name + (("  " + str(detail)) if detail != "" else ""))
    else:
        FAIL += 1
        fails.append(name)
        print("  ❌ " + name + (("  " + str(detail)) if detail != "" else ""))


def repo(td, files, gitignore=None, track=()):
    """造一个真 git 仓库（要真 git 状态，不能桩）。files={名字: 内容}；track=要 git add 的。"""
    subprocess.run(["git", "init", "-q", td], check=True)
    subprocess.run(["git", "-C", td, "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", td, "config", "user.name", "t"], check=True)
    if gitignore:
        open(os.path.join(td, ".gitignore"), "w").write(gitignore)
    for n, c in files.items():
        p = os.path.join(td, n)
        os.makedirs(os.path.dirname(p) or td, exist_ok=True)
        open(p, "w", encoding="utf-8").write(c)
    for n in track:
        subprocess.run(["git", "-C", td, "add", "-f", n], check=True)
    return td


def hy(path):
    ents = pf._entries(path)
    # _entries 返回 (name, is_dir, size) 三元组；_hygiene 只吃**文件**两元组（目录不算密钥/大件）
    files = [(n, sz) for n, is_dir, sz in ents if not is_dir]
    return pf._hygiene({"exists": True, "path": path, "files": files})


with tempfile.TemporaryDirectory(prefix="pf-sec-") as base:
    # 阶1：未入库 + gitignore 覆盖 + 含真值形态 ⇒ 不算坏项
    d1 = repo(os.path.join(base, "d1"), {".env": "TIGERTRADE_GITHUB_PAT=%s\n" % REAL},
              gitignore=".env\n")
    h1 = hy(d1)
    chk("阶1 未入库的 .env（含真值形态）⇒ 坏项 0（没入库就不是泄漏面）",
        h1["secrets"] == [] and len(h1["secrets_local"]) == 1, h1["secrets"])

    # 阶2：已入库的占位模板
    d2 = repo(os.path.join(base, "d2"), {".env.example": "# PAT=ghp_xxx\nALLOW=1\n"},
              track=[".env.example"])
    h2 = hy(d2)
    chk("阶2 已入库的占位模板 ⇒ 坏项 0、模板 1", h2["secrets"] == [] and len(h2["secrets_tmpl"]) == 1,
        (h2["secrets"], h2["secrets_tmpl"]))

    # 阶3 ★负控：已入库 + 真值 ⇒ 必须红
    d3 = repo(os.path.join(base, "d3"), {".env": "PAT=%s\n" % REAL}, track=[".env"])
    h3 = hy(d3)
    chk("阶3 ★负控：已入库的 .env 含真值 ⇒ **坏项 1**（判据仍能红，不是把门开大）",
        len(h3["secrets"]) == 1, h3["secrets"])

    # 阶4 ★负控：模板名里塞真值
    d4 = repo(os.path.join(base, "d4"), {".env.example": "PAT=%s\n" % REAL}, track=[".env.example"])
    h4 = hy(d4)
    chk("阶4 ★负控：模板名里塞真值 ⇒ 坏项 1（名字不能豁免内容）",
        len(h4["secrets"]) == 1 and h4["secrets_tmpl"] == [], h4["secrets"])

    # 阶5：入库、非模板名、扫不到真值
    d5 = repo(os.path.join(base, "d5"), {"credentials.json": "{\"a\":1}\n"}, track=["credentials.json"])
    h5 = hy(d5)
    chk("阶5 入库、非模板名、扫不到真值 ⇒ 坏项 1（空输出只能证明没查到，不能证明没有）",
        len(h5["secrets"]) == 1, h5["secrets"])

    # 阶6：非 git 目录
    d6 = os.path.join(base, "d6")
    os.makedirs(d6)
    open(os.path.join(d6, ".env"), "w").write("X=1\n")
    h6 = hy(d6)
    chk("阶6 非 git 目录里的 .env ⇒ 本地档（扫不到 git ≠ 有风险），坏项 0",
        h6["secrets"] == [] and len(h6["secrets_local"]) == 1, h6["secrets"])

    # 阶7：旧口径复算 —— 证明修复前的判定在阶1/阶2 上会红（=这两个修复不是"本来就没问题"）
    def old_secrets(path):
        return [n for n, is_dir, _sz in pf._entries(path)
                if not is_dir and any(p in n.lower() for p in pf._SECRET_PAT)]
    chk("阶7 旧口径（只按文件名）在阶1 上给 1 件坏项 ⇒ 误报确实存在，不是我编的",
        len(old_secrets(d1)) == 1 and hy(d1)["secrets"] == [], old_secrets(d1))
    chk("阶7b 旧口径在阶2 上给 1 件坏项 ⇒ 逼项目删占位模板，也是误报",
        len(old_secrets(d2)) == 1 and hy(d2)["secrets"] == [], old_secrets(d2))

print("\n自证：%d/%d 通过" % (OK, OK + FAIL))
sys.exit(0 if FAIL == 0 else 1)
