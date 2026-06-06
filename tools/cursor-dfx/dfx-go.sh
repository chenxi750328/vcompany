#!/usr/bin/env bash
# WSL wrapper → Windows PowerShell dfx-go.ps1
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
WIN_ROOT="$(wslpath -w "$ROOT")"
exec powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$WIN_ROOT\\dfx-go.ps1" "$@"
