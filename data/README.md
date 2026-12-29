# data/ 目录说明（TSK-EXE-20261229162719-850 · 总裁裁 TSK-DEC-1001=A）

本仓（vcompany）为**公开仓**，`data/` 仅放**范例/占位**数据，不得放任何真实公司数据。

- 真实公司数据台账（task-registry、claims、记忆、审计流等）一律存**私有仓** `/home/cx/vcompany-ledger`（本地、无远程、已加 .gitignore 防推送）。
- 原设计如此：公开仓放结构与范例，私有数据隔离在本地私有仓。
- 本目录受 `tools/pre-push-scan.sh` 保护：任何 `data/` 下非范例文件（非 `.gitkeep`/`README.md`/`examples/`）都会被推送前扫描拦截。

## 子目录
- `examples/` — 无害范例数据（占位用）。
