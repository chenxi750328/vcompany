#!/usr/bin/env bash
# 注册并启动 vcompany 仓库 self-hosted runner（WSL/Linux）
# 安装目录：~/actions-runner-vcompany · systemd user 服务：vcompany-actions-runner
set -euo pipefail

RUNNER_VERSION="${RUNNER_VERSION:-2.334.0}"
RUNNER_DIR="${RUNNER_DIR:-$HOME/actions-runner-vcompany}"
REPO="${GITHUB_REPO:-chenxi750328ai/vcompany}"
RUNNER_NAME="${RUNNER_NAME:-wsl-vcompany}"
SERVICE_NAME="vcompany-actions-runner.service"

mkdir -p "$RUNNER_DIR"
cd "$RUNNER_DIR"

if [[ ! -f ./config.sh ]]; then
  TARBALL="actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz"
  if [[ ! -f "$TARBALL" ]]; then
    echo "下载 runner ${RUNNER_VERSION} …"
    if curl -fsSL -o "$TARBALL" \
      "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/${TARBALL}"; then
      :
    else
      echo "直连失败，尝试镜像 …"
      curl -fsSL -o "$TARBALL" \
        "https://ghfast.top/https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/${TARBALL}"
    fi
  fi
  tar xzf "$TARBALL"
fi

unset GH_TOKEN GITHUB_TOKEN
if ! gh auth status -h github.com >/dev/null 2>&1; then
  echo "FAIL: 需 gh 已登录 chenxi750328ai（有 repo workflow 权限）" >&2
  exit 1
fi

REG_TOKEN="$(gh api "repos/${REPO}/actions/runners/registration-token" -X POST -q .token)"
./config.sh \
  --url "https://github.com/${REPO}" \
  --token "$REG_TOKEN" \
  --name "$RUNNER_NAME" \
  --labels self-hosted,Linux,X64,vcompany \
  --unattended \
  --replace

mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/${SERVICE_NAME}" <<EOF
[Unit]
Description=GitHub Actions self-hosted runner (vcompany)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${RUNNER_DIR}
ExecStart=${RUNNER_DIR}/run.sh
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable "$SERVICE_NAME"
systemctl --user restart "$SERVICE_NAME"

if command -v loginctl >/dev/null && [[ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" != "yes" ]]; then
  echo "提示: 若 WSL 重启后 runner 不常驻，可执行: sudo loginctl enable-linger $(id -un)"
fi

sleep 3
gh api "repos/${REPO}/actions/runners" -q '.runners[] | "\(.name) \(.status)"'
echo "OK: runner 已注册并启动 · 目录 ${RUNNER_DIR}"
