#!/bin/bash
# 同步 Windows Gemini OAuth 凭证到 WSL
# 这样 WSL Remote VS Code 的 Gemini 扩展跳过 Sign in，直接用已有 token
# Windows 本机 Sign in 一次后，token 会定期刷新；同步后 WSL 也能用

WIN_CREDS="/mnt/c/Users/chenx/.gemini"
WSL_CREDS="$HOME/.gemini"

if [ ! -d "$WIN_CREDS" ]; then
    echo "Gemini 凭证目录不存在。请在 Windows VS Code 先完成 Sign in"
    exit 1
fi

mkdir -p "$WSL_CREDS"

# 复制 OAuth 凭证
if [ -f "$WIN_CREDS/oauth_creds.json" ]; then
    cp "$WIN_CREDS/oauth_creds.json" "$WSL_CREDS/"
    echo "OK: oauth_creds.json 已同步"
else
    echo "WARN: oauth_creds.json 不存在，Gemini 可能未登录"
fi

# 复制 Google 应用默认凭证（VS Code 扩展也用这个）
WIN_ADC="/mnt/c/Users/chenx/AppData/Local/google-vscode-extension/auth"
if [ -d "$WIN_ADC" ]; then
    WSL_ADC="$HOME/.config/google-vscode-extension/auth"
    mkdir -p "$WSL_ADC"
    cp -r "$WIN_ADC/"* "$WSL_ADC/" 2>/dev/null
    echo "OK: 应用默认凭证已同步"
fi

# 设置权限
chmod 600 "$WSL_CREDS"/*.json 2>/dev/null
echo "完成。Reload WSL VS Code 窗口后 Gemini 应可用"
