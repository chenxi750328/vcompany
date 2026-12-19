#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-reviews-link.py —— 免密票的三阶自证（R-20261211）。

背景（总裁 2026-12-04）：「手机发的链接要能直接点进去，不要进去又输入账号密码。」
判据分三阶，缺一阶就不算验过：
  一阶 坏件必红：改一个字符 / 换密钥 / 过期票 ⇒ verify 必须 False（否则等于没有门）
  二阶 好件必绿：新签的票 ⇒ verify True，且链接里确实带 /go?t=…&to=…
  三阶 负控在场：不是「什么都放行」——空票、少一段、非数字有效期都必须 False

跑法：python3 tools/_test-reviews-link.py   rc=0 全过
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "reviews-site"))

FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:160]) if not cond and detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    # 用独立密钥文件，别碰生产密钥
    os.environ["REVIEWS_LINK_KEY"] = "/tmp/_test-reviews-link.key"
    try:
        os.remove("/tmp/_test-reviews-link.key")
    except FileNotFoundError:
        pass
    import linktoken as lt

    print("[一阶] 坏件必红")
    tok = lt.make()
    chk("改末位字符 ⇒ False", lt.verify(tok[:-1] + ("a" if tok[-1] != "a" else "b")) is False)
    chk("过期票（ttl=-1 天）⇒ False", lt.verify(lt.make(ttl_days=-1)) is False)
    chk("空串 ⇒ False", lt.verify("") is False)
    chk("没有签名段 ⇒ False", lt.verify(str(int(time.time()) + 999)) is False)
    chk("有效期非数字 ⇒ False", lt.verify("abc.deadbeef") is False)
    # 换密钥（模拟伪造者不知道 secret）⇒ False
    saved = lt.key()
    lt.KEY_PATH.write_bytes(os.urandom(32).hex().encode())
    chk("换密钥后旧票失效 ⇒ False", lt.verify(tok) is False)
    lt.KEY_PATH.write_bytes(saved)

    print("[二阶] 好件必绿")
    lt.KEY_PATH.write_bytes(saved)
    tok2 = lt.make()
    chk("新票 ⇒ True", lt.verify(tok2) is True)
    url = lt.link("https://example.com/reviews", "req.html", "REQ-003")
    chk("链接走 /go?t=…&to=…", "/go?t=" in url and "&to=" in url, url)
    chk("目标锚点被编码进 to", "%23REQ-003" in url, url)

    print("[三阶] 负控：门没被放空（用真实 HTTP 端点再验一遍）")
    # 实机端点用的是生产密钥（~/.config/cog/reviews-link.key），所以这一阶必须用生产密钥签票，
    # 否则签出来的票服务端当然不认——那不是门坏了，是测试签错了密钥。
    os.environ.pop("REVIEWS_LINK_KEY", None)
    import importlib
    importlib.reload(lt)
    tok2 = lt.make()

    base = os.environ.get("REVIEWS_LOCAL", "http://127.0.0.1:8300")
    try:
        import urllib.error
        import urllib.request
        req = urllib.request.Request(base + "/__auth_check")
        code_none = 0
        try:
            urllib.request.urlopen(req, timeout=5)
            code_none = 200
        except urllib.error.HTTPError as e:
            code_none = e.code
        chk("无 cookie ⇒ 401（实机）", code_none == 401, code_none)

        req = urllib.request.Request(base + "/__auth_check", headers={"Cookie": "reviews_auth=" + tok2})
        chk("带有效票 ⇒ 204（实机）", urllib.request.urlopen(req, timeout=5).status == 204)

        req = urllib.request.Request(base + "/__auth_check", headers={"Cookie": "reviews_auth=" + tok2[:-1] + "x"})
        bad = 0
        try:
            urllib.request.urlopen(req, timeout=5)
            bad = 200
        except urllib.error.HTTPError as e:
            bad = e.code
        chk("带篡改票 ⇒ 401（实机）", bad == 401, bad)
    except Exception as e:  # noqa: BLE001
        chk("实机端点可达（8300 在跑）", False, e)

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（坏件红 / 好件绿 / 负控未被放空）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
