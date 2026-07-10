# vp-dashboard (18766) · systemd 与 VCOMPANY_PROFILE

真源：`data/deploy/profile.dev-lab.example.json` · schema：`data/deploy/vcompany-runtime-profile.schema.json`

## 原则

- **仅**通过 `VCOMPANY_PROFILE` 指向 deploy profile；进程内 `bootstrap_deploy_env()` 写入 `VCOMPANY_DATA_ROOT` / `VCOMPANY_ROOT`。
- **禁止**在 unit 或 shell 里单独 `export VCOMPANY_DATA_ROOT=` 覆盖 profile（integration gate 会 FAIL）。
- 代码 checkout（worktree）与统一用户数据根分离：`codeRoot=${VCOMPANY_ROOT}`，`dataRoot` 为绝对路径。

## 用户级 systemd 示例

`~/.config/systemd/user/vp-dashboard-18766.service`：

```ini
[Unit]
Description=vcompany vp-dashboard (profile-driven)
After=network.target

[Service]
Type=simple
WorkingDirectory=/home/cx/.cursor/worktrees/vcompany-m0-runtime
Environment=VCOMPANY_ROOT=/home/cx/.cursor/worktrees/vcompany-m0-runtime
Environment=VCOMPANY_PROFILE=/home/cx/.cursor/worktrees/vcompany-m0-runtime/data/deploy/profile.dev-lab.example.json
ExecStart=/usr/bin/python3 scripts/vp-dashboard-serve.py --bind 127.0.0.1 --port 18766
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

## 启停

```bash
systemctl --user daemon-reload
systemctl --user restart vp-dashboard-18766.service
curl -s http://127.0.0.1:18766/api/health
```

## 手工试验（与 gate 一致）

```bash
cd /home/cx/.cursor/worktrees/vcompany-m0-runtime
export VCOMPANY_ROOT="$PWD"
export VCOMPANY_PROFILE="$PWD/data/deploy/profile.dev-lab.example.json"
python3 scripts/vp-dashboard-serve.py --bind 127.0.0.1 --port 18766
```

integration 门禁（**unset** 手工 data/root env）：

```bash
env -u VCOMPANY_DATA_ROOT -u VCOMPANY_ROOT \
  VCOMPANY_PROFILE="$PWD/data/deploy/profile.dev-lab.example.json" \
  python3 scripts/m0-integration-try-int-gate.py --gate
```
