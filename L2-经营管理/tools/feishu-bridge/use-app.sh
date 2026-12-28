#!/bin/bash
# use-app.sh —— 把飞书桥切到新机器人（换应用）的凭据；一键、可回滚
#
# 用法: tools/feishu-bridge/use-app.sh <appId> <appSecret>
#
# 关键点：飞书的 open_id **按应用隔离** —— 换应用后旧 open_id 失效。
#   ⇒ 本脚本会打开一个"认主窗口"(creds.allowLearn=true)：
#      你给新机器人发第一条消息时，桥自动把你的新 open_id 学下来并写回 creds.json，然后关闭窗口。
#
# 回滚: cp /home/cx/.config/feishu-bridge/creds.json.bak-* /home/cx/.config/feishu-bridge/creds.json \
#       && systemctl --user restart feishu-bridge.service
set -euo pipefail
CREDS=/home/cx/.config/feishu-bridge/creds.json
APPID="${1:?用法: use-app.sh <appId> <appSecret>}"
APPSECRET="${2:?缺少 appSecret}"

[ -f "$CREDS" ] || { echo "缺少 $CREDS"; exit 1; }
BAK="$CREDS.bak-$(date +%m%d-%H%M)"
cp -a "$CREDS" "$BAK"
echo "  已备份: $BAK"

# 1) 写入新应用凭据 + 打开认主窗口（旧 open_id 存档备查）
python3 - "$CREDS" "$APPID" "$APPSECRET" <<'PY'
import json, sys
path, appid, secret = sys.argv[1:4]
d = json.load(open(path, encoding="utf-8"))
if d.get("appId") and d["appId"] != appid:
    d["defaultOpenId_oldApp"] = d.get("defaultOpenId")
    d["appId_oldApp"] = d["appId"]
d["appId"], d["appSecret"] = appid, secret
d["allowLearn"] = True            # 等第一条 DM 认主
json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(f"  已写入 appId={appid[:14]}…  认主窗口=开  旧open_id已存档为 defaultOpenId_oldApp")
PY
chmod 600 "$CREDS"

# 2) 验证凭据本身（tenant_access_token）
echo "  验证新凭据（tenant_access_token）…"
python3 - "$CREDS" <<'PY'
import json, sys, urllib.request
d = json.load(open(sys.argv[1], encoding="utf-8"))
req = urllib.request.Request(
    "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
    data=json.dumps({"app_id": d["appId"], "app_secret": d["appSecret"]}).encode(),
    headers={"Content-Type": "application/json"})
try:
    r = json.load(urllib.request.urlopen(req, timeout=15))
    if r.get("code") == 0:
        print(f"  ✅ 凭据有效（token 有效期 {r.get('expire')}s）")
    else:
        print(f"  ❌ 凭据无效: {r}"); sys.exit(1)
except Exception as e:
    print(f"  ❌ 请求失败: {e}"); sys.exit(1)
PY

# 3) 重启桥（改用新应用的长连接）
echo "  重启飞书桥…"
systemctl --user restart feishu-bridge.service
sleep 8
echo "  服务: $(systemctl --user is-active feishu-bridge.service)"
tail -3 /home/cx/dptest/reports/feishu-bridge.log | sed 's/^/    /'
echo
echo "★ 现在请用飞书给【新机器人】发一句话（例如：@陈小九-DP 你好）"
echo "  桥会自动认主（学到你在这个应用下的新 open_id），随后即可正常收发。"
echo "  验证:  tail -5 /home/cx/dptest/reports/feishu-bridge.log"
