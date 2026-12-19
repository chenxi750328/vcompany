#!/usr/bin/env bash
# 把迁移出来的 bundle 装进一个 DSH profile（0.2.0-rc.2 的安装语义）。
#
# 依据：@deepseek-ai/dsh-app-boot 文档——
#   "A profile is a directory under $DSH_HOME/profiles/<name> holding a package.json
#    (out-of-tree plugin dependencies plus the profile manifest `dsh.profile` with its
#    ordered `bundles` list) and a cordis.patch.yml ... Bundles are npm packages whose
#    manifest declares `"dsh": { "bundle": { "patch": ... } }`"
# 所以安装 = 1) 把包做成该 profile 的依赖 2) 把包名追加进 dsh.profile.bundles。
#
# 用法：
#   ./dsh02-install-bundles.sh --profile-dir ~/.dsh-02/profiles/web --bundles /tmp/dsh-bundles
#   ./dsh02-install-bundles.sh ... --wire-only      # 不跑 pnpm，只改 manifest（干跑/离线）
set -euo pipefail

PROFILE_DIR=""; BUNDLES=""; WIRE_ONLY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile-dir) PROFILE_DIR="$2"; shift 2 ;;
    --bundles)     BUNDLES="$2"; shift 2 ;;
    --wire-only)   WIRE_ONLY=1; shift ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
[[ -n "$PROFILE_DIR" && -n "$BUNDLES" ]] || { echo "用法: $0 --profile-dir <dir> --bundles <dir> [--wire-only]" >&2; exit 2; }
[[ -f "$BUNDLES/MANIFEST.json" ]] || { echo "找不到 $BUNDLES/MANIFEST.json（先跑 dsh02-migrate-presets.py）" >&2; exit 2; }
[[ -f "$PROFILE_DIR/package.json" ]] || { echo "profile 缺 package.json: $PROFILE_DIR" >&2; exit 2; }

echo "== 备份 $(date +%Y%m%d-%H%M%S)"
cp "$PROFILE_DIR/package.json" "$PROFILE_DIR/package.json.bak-$(date +%Y%m%d-%H%M%S)"

python3 - "$PROFILE_DIR/package.json" "$BUNDLES/MANIFEST.json" "$BUNDLES" <<'PY'
import json, sys, os
manifest_path, bundles_root = sys.argv[2], sys.argv[3]
pkg_path = sys.argv[1]
pkg = json.load(open(pkg_path, encoding="utf-8"))
man = json.load(open(manifest_path, encoding="utf-8"))

specs = [(p["bundle"], p["dir"]) for p in man["presets"]]
if man.get("media"):
    specs.append((man["media"]["bundle"], man["media"]["dir"]))

# profile 清单必须有 name+version：散布在插件目录下的"无包名"模块
# （如 profiles/web/plugins/*.js）由新版 dsh-plugin-package-inventory-deepseek
# 解析"最近的上层 package.json"作为身份，缺 version 会抛错，
# 进而让**每个 DeepSeek 请求**都失败（REQUEST_EXTENSION）。2026-09-30 实测。
pkg.setdefault("version", "1.0.0")

deps = pkg.setdefault("dependencies", {})
bundles = pkg.setdefault("dsh", {}).setdefault("profile", {}).setdefault("bundles", [])
added = []
for name, d in specs:
    deps[name] = "file:" + os.path.abspath(d)
    if name not in bundles:
        bundles.append(name)
        added.append(name)

json.dump(pkg, open(pkg_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
open(pkg_path, "a", encoding="utf-8").write("\n")
print(f"依赖 {len(deps)} 个；dsh.profile.bundles {len(bundles)} 条（新增 {len(added)}）")
PY

if [[ "$WIRE_ONLY" == "1" ]]; then
  # 离线/干跑：手动把包软链进 profile 的 node_modules，等价于 pnpm 装出来的解析结果
  mkdir -p "$PROFILE_DIR/node_modules/@vcompany"
  n=0
  while read -r name dir; do
    ln -sfn "$dir" "$PROFILE_DIR/node_modules/$name"
    n=$((n+1))
  done < <(python3 -c "
import json,os
m=json.load(open('$BUNDLES/MANIFEST.json'))
s=[(p['bundle'],p['dir']) for p in m['presets']]
s+= [(m['media']['bundle'],m['media']['dir'])] if m.get('media') else []
[print(n, os.path.abspath(d)) for n,d in s]")
  echo "== 软链 $n 个包到 $PROFILE_DIR/node_modules（--wire-only 模式）"
else
  echo "== pnpm install（profile: $PROFILE_DIR）"
  ( cd "$PROFILE_DIR" && pnpm install --config.confirmModulesPurge=false 2>&1 | tail -12 )
fi

echo "== 完成。dsh.profile.bundles 现在包含："
python3 -c "
import json;p=json.load(open('$PROFILE_DIR/package.json'));print('  '+'\n  '.join(p['dsh']['profile']['bundles']))"
