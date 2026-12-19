#!/usr/bin/env python3
"""role-gate.py —— L1 预防层：角色校验门禁。

判据：任务类型与执行者席位必须匹配。
- 编排器（VP）不能直接执行：架构设计、需求分析、开发、测试、QA
- 这些任务必须派给对应席位的 AG

用法：
  python3 tools/role-gate.py --task-type <type> --executor <ag-id>
  python3 tools/role-gate.py --check "架构设计" "陈小九"

退出码：0=PASS, 1=FAIL（角色不匹配）
"""
import argparse
import json
import sys
from pathlib import Path

# 任务类型 → 允许的执行席位
ROLE_POLICY = {
    "架构设计": ["chenfangxian", "chenfangjin"],
    "需求分析": ["chenfangsi", "chenfangduan", "chenfangyuan"],
    "开发": ["chenzhengfei", "chenfangzhu"],
    # 2026-11-11 总裁裁定（PROP-20261111 / R-019）：测试 / QA检查 / 审计 三分。
    # 测试 = test 席；QA检查 = qa 席；审计 = audit 席（独立审计，不派项目活）。
    "测试": ["chenzhengqi"],
    "QA检查": ["chenfangse", "chenzhenggu"],
    "审计": ["chenkelao"],
    "QA/审计": ["chenfangse", "chenzhenggu", "chenkelao"],
    "CCB": ["chenxiaoqi"],
    "probe": ["chenxiaoliu"],
    # 编排器能做的
    "建单": ["chenxiaojiu"],
    "派单": ["chenxiaojiu"],
    "跟踪": ["chenxiaojiu"],
    "验收": ["chenxiaojiu"],
    "上台机制": ["chenxiaojiu"],
    "总裁裁决流转": ["chenxiaojiu"],
}

# 别名映射
TASK_ALIASES = {
    "架构": "架构设计",
    "TR2架构": "架构设计",
    "TR3 AR": "架构设计",
    "需求": "需求分析",
    "OR分解": "需求分析",
    "SR分解": "需求分析",
    "写代码": "开发",
    "实现": "开发",
    "TDD": "开发",
    "测试用例": "测试",
    "四层覆盖": "测试",
    "QA审查": "QA检查",
    "检查单": "QA检查",
    "审计检查": "审计",
    # 2026-11-11 陈方瑟(qa席)评审发现：这两条曾走 "QA/审计" 合并别名（允许三人），
    # 导致「过程审计」可派给 chenkelao（破红线：独立审计不派项目活）。
    # 按职务归属拆开：过程审计 = qa 席职责；独立审计 = audit 席职责。
    "过程审计": "QA检查",
    "独立审计": "审计",
    "变更控制": "CCB",
    "探针": "probe",
    "环境检查": "probe",
}

def normalize_task(task: str) -> str:
    """Normalize task type to canonical form."""
    task = task.strip()
    for alias, canonical in TASK_ALIASES.items():
        if alias in task:
            return canonical
    return task

def check_role(task_type: str, executor: str) -> tuple[bool, str]:
    """Check if executor can do task_type. Returns (pass, message)."""
    canonical = normalize_task(task_type)
    
    # Check if executor is in the allowed list for this task
    allowed = ROLE_POLICY.get(canonical)
    if allowed is None:
        # 未知任务类型：fail-closed（2026-11-11 陈方锦 chenfangjin 评审发现）。
        # 原实现为 "allow by default"，实测 `--task-type 随便什么` 也 rc=0 ⇒ 门禁形同虚设：
        # 陈方锦的全部工作（评审/复核）走的正是未登记类型，等于长期无门禁。
        # 要新增类型必须在 ROLE_POLICY 或 TASK_ALIASES 显式登记。
        return False, (
            f"FAIL: unknown task type '{canonical}' — fail-closed. "
            f"请先登记到 ROLE_POLICY/TASK_ALIASES 再派单"
        )
    
    if executor in allowed:
        return True, f"PASS: {executor} can do {canonical}"
    
    # Check if executor is the orchestrator (VP)
    if executor == "chenxiaojiu":
        # VP can only do orchestration tasks
        orchestration_tasks = [k for k, v in ROLE_POLICY.items() if "chenxiaojiu" in v]
        if canonical not in orchestration_tasks:
            return False, f"FAIL: 编排器（chenxiaojiu）不能直接执行 {canonical}。必须派给：{', '.join(allowed)}"
    
    return False, f"FAIL: {executor} not in allowed list for {canonical}: {allowed}"

def main():
    parser = argparse.ArgumentParser(description="L1 role validation gate")
    parser.add_argument("--task-type", "--task", required=True, help="Task type (e.g., 架构设计, 需求分析, 开发)")
    parser.add_argument("--executor", "--by", required=True, help="Executor AG id (e.g., chenfangxian)")
    args = parser.parse_args()
    
    ok, msg = check_role(args.task_type, args.executor)
    print(msg)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
