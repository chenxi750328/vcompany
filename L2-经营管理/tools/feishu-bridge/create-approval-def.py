#!/usr/bin/env python3
"""create-approval-def.py —— 用 API 建「IPD 评审裁决」审批定义（总裁签）

复算依据：POST /approval/v4/approvals（创建审批定义），权限 approval:approval。
官方限制：API 创建的审批定义无法从审批管理后台或 API 停用/删除。

用法:
  python3 tools/feishu-bridge/create-approval-def.py
复算:
  返回 approval_code，落格 reviews-site/data/approval.json
"""
import json
import pathlib
import urllib.request
import urllib.error

APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')
OUT = pathlib.Path('/home/cx/dptest/reviews-site/data/approval.json')
PRESIDENT = "ou_536096f6e47821e73bb125ef1c360030"  # 猪头沉
API = "https://open.feishu.cn/open-apis"


def token(app):
    req = urllib.request.Request(API + "/auth/v3/tenant_access_token/internal",
                                 data=json.dumps({"app_id": app["appId"], "app_secret": app["appSecret"]}).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=15).read())["tenant_access_token"]


def main():
    cfg = json.loads(APPS.read_text(encoding="utf-8"))
    app = next((x for x in cfg.get("apps", []) if x.get("bot") == "陈小九a"), None)
    if not app:
        print("缺凭据"); return 2

    form = [
        {"id": "topic", "type": "input", "name": "@i18n@topic", "required": True},
        {"id": "verdict", "type": "select", "name": "@i18n@verdict", "required": True,
         "options": [{"value": "Go"}, {"value": "No-Go"}, {"value": "条件Go"}]},
        {"id": "conditions", "type": "input", "name": "@i18n@conditions", "required": False},
        {"id": "doc", "type": "input", "name": "@i18n@doc", "required": False},
        {"id": "gate", "type": "input", "name": "@i18n@gate", "required": False},
    ]

    body = {
        "approval_name": "@i18n@ipd_verdict",
        "description": "@i18n@ipd_desc",
        "viewers": [{"viewer_type": "TENANT"}],
        "form": {"form_content": json.dumps(form, ensure_ascii=False)},
        "node_list": [
            {"id": "START"},
            {"id": "NODE1", "name": "@i18n@node1", "node_type": "OR",
             "approver": [{"type": "Personal", "user_id": PRESIDENT}]},
            {"id": "END"},
        ],
        "settings": {"quick_approval_option": 1},
        "i18n_resources": [{
            "locale": "zh-CN",
            "is_default": True,
            "texts": [{"key": k, "value": v} for k, v in {
                "@i18n@ipd_verdict": "IPD 评审裁决",
                "@i18n@ipd_desc": "门径评审裁决签（总裁签，编排者不可自签 §15）",
                "@i18n@topic": "议题",
                "@i18n@verdict": "裁决",
                "@i18n@conditions": "条件/理由",
                "@i18n@doc": "关联文档",
                "@i18n@gate": "门禁 gate_id",
                "@i18n@node1": "总裁签裁决",
            }.items()],
        }],
    }

    req = urllib.request.Request(API + "/approval/v4/approvals",
                                 data=json.dumps(body, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                         "Authorization": "Bearer " + token(app)},
                                 method="POST")
    try:
        d = json.loads(urllib.request.urlopen(req, timeout=20).read())
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, e.read().decode()[:400])
        return 1

    print(json.dumps(d, ensure_ascii=False)[:800])
    code = (d.get("data") or {}).get("approval_code")
    if d.get("code") == 0 and code:
        OUT.write_text(json.dumps({"approval_code": code, "created_at": __import__("datetime").datetime.now().isoformat(),
                                   "approver": PRESIDENT, "form": form}, ensure_ascii=False, indent=2), encoding="utf-8")
        print("approval_code =", code, "→ 落格", OUT)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
