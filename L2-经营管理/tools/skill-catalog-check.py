#!/usr/bin/env python3
"""P3-A catalog 双向判据检查（陈方思 2026-12-09 20:00 评审 #3）

判据（双向）：
  缺失 = 0  —— 白名单声明的 28 个文件系统技能 + browserctl（插件）全部在目录里
  多余 ⊆ 容忍插件技能 {browser-skill}  —— 任何未声明的多余项都要红
声明来源：/home/cx/dptest/data/skills-curated-chenzhengqiu/（目录本身即白名单，
          运行时读目录，不硬编码名单，防漂移）

四阶自证（R-20261211，评审 #4 增阶4 断链负控）：
  阶1 真实目录数据        → 应 GREEN
  阶2 负控·缺失方向：删掉 memory-skill → 应 RED
  阶3 负控·多余方向：塞一个未声明插件名 evil-undeclared-plugin（path=null）→ 应 RED
  阶4 负控·断链方向：把一条 FS 技能 path 改成不存在路径（符号链接目标被删的模拟）→ 应 RED

用法：python3 tools/skill-catalog-check.py <skills-json-file>
     （skills/list --raw 输出文件，必填；评审 #4 条件③：去掉 /tmp 硬编码默认值）
退出码：0 = 四阶全部符合预期 / 1 = 任何一阶不符（判据坏了或目录真红了）
       64 = 用法错误（缺参数 / -h / --help）
"""
import json, sys, os

CURATED = '/home/cx/dptest/data/skills-curated-chenzhengqiu'
DECLARED_PLUGIN = {'browserctl'}              # 插件注册，在白名单内（评审 #1：白名单 29 = 28 + browserctl）
TOLERATED_EXTRA_PLUGINS = {'browser-skill'}  # 已知插件技能，容忍多余项（评审 #2：不算泄漏；去掉=插件层另立项）

def declared_fs():
    """白名单文件系统技能 = curated 目录下的符号链接（README.md 除外）。"""
    return {e for e in os.listdir(CURATED)
            if not e.startswith('.') and e != 'README.md'
            and os.path.islink(os.path.join(CURATED, e))}

def load_skills(path):
    """文件可能是单行 server-response JSON + 尾随 null 行；逐行取第一个可解析文档。"""
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if not line or line == 'null':
            continue
        doc = json.loads(line)
        sk = doc['result']['value']['skills']
        return [{'name': s.get('name'), 'path': s.get('path')} for s in sk]
    raise SystemExit('no JSON doc in ' + path)

def check(observed):
    fs_names   = {s['name'] for s in observed if s['path'] not in (None, '(none)', '')}
    plug_names = {s['name'] for s in observed if s['path'] in (None, '(none)', '')}
    declared   = declared_fs()
    missing_fs     = declared - fs_names              # 白名单 FS 技能缺失
    missing_plugin = DECLARED_PLUGIN - plug_names     # 白名单插件缺失
    extras = (fs_names | plug_names) - declared - DECLARED_PLUGIN - TOLERATED_EXTRA_PLUGINS
    broken = [s['name'] for s in observed
              if s['path'] not in (None, '(none)', '') and not os.path.exists(s['path'])]
    red = bool(missing_fs or missing_plugin or extras or broken)  # 评审 #4 条件①：broken 必须入红（断链=坏项）
    info = {'n_observed': len(observed), 'n_declared_fs': len(declared),
            'missing_fs': sorted(missing_fs), 'missing_plugin': sorted(missing_plugin),
            'extras': sorted(extras), 'broken_paths': sorted(broken)}
    return red, info

def run_case(label, observed, expect_red):
    red, info = check(observed)
    ok = (red == expect_red)
    print(f'{label}: {"RED" if red else "GREEN"} (expect {"RED" if expect_red else "GREEN"}) '
          f'{"OK" if ok else "MISMATCH"} {json.dumps(info, ensure_ascii=False)}')
    return ok

USAGE = ('usage: python3 tools/skill-catalog-check.py <skills-json-file>\n'
         '       <skills-json-file> = skills/list --raw 输出文件（必填，无默认值）')

def main():
    args = sys.argv[1:]
    if not args:
        print(USAGE, file=sys.stderr)
        sys.exit(64)
    if args[0] in ('-h', '--help'):
        print(USAGE)
        sys.exit(0)
    path = args[0]
    if not os.path.isfile(path):
        print(f'error: input file not found: {path}', file=sys.stderr)
        sys.exit(1)
    observed = load_skills(path)
    print(f'input: {path}  (N={len(observed)})')
    ok1 = run_case('阶1 真实目录数据', observed, expect_red=False)
    mutated_missing = [s for s in observed if s['name'] != 'memory-skill']
    ok2 = run_case('阶2 负控·缺失方向（删 memory-skill）', mutated_missing, expect_red=True)
    mutated_extra = observed + [{'name': 'evil-undeclared-plugin', 'path': None}]
    ok3 = run_case('阶3 负控·多余方向（塞未声明插件名）', mutated_extra, expect_red=True)
    # 阶4 负控·断链方向（评审 #4 条件②）：把第一条有 path 的技能指到不存在路径，模拟符号链接目标被删
    mutated_broken = [dict(s) for s in observed]
    for s in mutated_broken:
        if s['path'] not in (None, '(none)', ''):
            s['path'] = '/nonexistent-p3a-broken-control/SKILL.md'
            break
    ok4 = run_case('阶4 负控·断链方向（path 指向不存在文件）', mutated_broken, expect_red=True)
    ok = ok1 and ok2 and ok3 and ok4
    print('SELF-TEST', 'PASS' if ok else 'FAIL')
    sys.exit(0 if ok else 1)

main()