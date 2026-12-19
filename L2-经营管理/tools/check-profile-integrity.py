#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DSH profile 完整性检查器 (profile integrity checker).

审计一个 DSH 0.2 profile 的组合结果 (``dsh --profile <name> --dump-config``)
以及用户层补丁文件 (``<profile>/cordis.patch.yml``)，找出"配置看起来生效、
实际没生效 / 生效成了别的东西"的缺陷。

它**只读**：不写任何 DSH 配置、不改 profile、不重启服务。
唯一的写操作是 ``--json-out`` 指定的报告文件（默认
``/home/cx/dptest/reports/profile-integrity.json``）。

检查项 (规则号即 JSON 中 finding 的 id)
--------------------------------------
DSH-PI-001  同一作用域内重复 id（顶层；后出现者胜出 ⇒ 先出现者成为死配置）
DSH-PI-002  同一作用域内重复 id（preset 子树 / group 子树内）
DSH-PI-003  同作用域内同一插件模块被两个 id 注册，且都 enabled（重复注册风险）
DSH-PI-004  同作用域内同一插件模块多次出现但启用状态不对称（一个 disabled 一个 enabled）
DSH-PI-005  同一插件模块既出现在 preset 子条目里、又出现在顶层（作用域不同、配置易漂移）
DSH-PI-006  本地路径条目 (./plugins/*.js 或 file://) 文件不存在 / 不可读
DSH-PI-007  模块说明符无法解析（包不存在 / 拼写错误）
DSH-PI-008  node_modules 里的符号链接是断链（dangling symlink）
DSH-PI-009  被启用条目的模块无法 import（运行时会静默不激活）
DSH-PI-010  同一作用域内两个 enabled 条目注册同一个 serviceName（cordis provide 会抛错）
DSH-PI-011  preset 内注册 service 的行没有 isolate realm（preset 挂载会抛错）
DSH-PI-012  补丁 insert 块内部重复 id / 同一补丁文件内重复 id
DSH-PI-013  insert 的 id 在基础树里已存在 ⇒ 影子插入（后插入者胜出，原条目的字段被静默丢弃）
DSH-PI-014  非 insert 补丁行目标 id 不存在或 name 断言不符 ⇒ 补丁被静默跳过
DSH-PI-015  补丁整体替换 config ⇒ 基础树里的 config 字段被静默丢弃
DSH-PI-016  补丁文件缩进异常（同一 insert 块内兄弟条目缩进不一致 ⇒ 可能落到错误父节点）
DSH-PI-017  补丁文件同一 mapping 内重复键（YAML 后键覆盖前键，静默丢失）
DSH-PI-018  补丁行出现 schema 未定义的字段（``entryMetadata`` 之外的键）
DSH-PI-019  linked root 插件（profile node_modules 指向 profiles 树之外）的依赖不完整

解析模型（两层，见 dsh-app-boot）
--------------------------------
1. 原生 ESM 解析：裸包名从所在补丁层目录（dump 里的 ``# == <layer>`` 标记）与
   profile 目录开始。
2. **interception layer**：插件模块（profile 树内或 linked root）发出的裸包请求会被
   路由到 ``<profileParent>/node_modules`` 与 profile/node_modules / 安装目录
   （``findInterceptionLayer`` / ``computeProfileLayer``）。因此**纯 node 的 import
   冒烟测试会低估真实可解析性**——典型例子：``dsh-session-mail`` 依赖
   ``@deepseek-ai/dsh-tools``，在它的真实目录下解析不到，但 profile 拦截层里有，
   运行时可正常加载。本检查器对这种"拦截层能补上"的 import 失败降级为 MEDIUM。

退出码: 0 = 无 CRITICAL/HIGH；1 = 存在 CRITICAL/HIGH；2 = 检查器自身出错。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    import yaml  # PyYAML
except ImportError:  # pragma: no cover
    sys.stderr.write("check-profile-integrity: PyYAML is required (python3-yaml)\n")
    sys.exit(2)


# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #

VERSION = "1.0.0"

SEV_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
FAIL_SEVERITIES = {"CRITICAL", "HIGH"}

# 权威来源: `dsh --profile <p> --dump-config-schema` -> $defs/entryMetadata
ENTRY_FIELDS = {"id", "name", "config", "group", "disabled", "inject", "intercept", "isolate"}
PATCH_FIELDS = ENTRY_FIELDS | {"insert"}

BUILTIN_PREFIX = "cordis:"
#: 结构性 builtin：重复出现是设计使然，不算同名重复注册
BUILTIN_GROUP_NAMES = {"cordis:group", "cordis:include"}

JS_TAG = "tag:yaml.org,2002:js"

# service 注册模式：`super(ctx, "name")` / `static provide = "name"`
RE_SERVICE_SUPER = re.compile(r"""super\s*\(\s*ctx\s*,\s*["']([A-Za-z_$][\w$]*)["']""")
RE_SERVICE_PROVIDE = re.compile(r"""static\s+provide\s*[:=]\s*["']([A-Za-z_$][\w$]*)["']""")

TEXT_EXT = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}
SKIP_DIRS = {"node_modules", ".git", "dist-types", "types"}

LIMITATION_NOTES = [
    "规则 DSH-PI-001/002 的‘胜出者’结论来自 cordis-plugin-loader 的实现"
    "（EntryGroup.update 用 Object.fromEntries 建 map，重复 id 后者覆盖前者，"
    "随后只 create 一次），不是运行时实测；本检查器不启动服务，避免影响在线实例。",
    "DSH-PI-003/004 只比较‘模块身份’（解析后的真实文件路径）。两个不同包各自注册同名 "
    "service 的情况由 DSH-PI-010 覆盖；同包不同子路径导出不同模块时不视为重复。",
    "DSH-PI-010/011 的 serviceName 是从包源码文本用正则提取的启发式结果："
    "动态注册（反射、工厂、变量名）会漏检；未打包/压缩过的源码才能提取。",
    "DSH-PI-011 只覆盖 preset 子树，因为 '--dump-config' 无法判断 isolate realm 的"
    "最终归属；host 顶层树不做该判断。",
    "DSH-PI-009（import 冒烟测试）用 node 动态 import 单个模块，与 Loader 的绑定过程"
    "（unwrapExports / plugin 注册 / inject 解析）不同：import 成功 ≠ 一定能激活，"
    "import 失败也不等于运行时一定失败——DSH 的 interception layer 可能替插件补上依赖"
    "（本检查器对这种失败降级为 MEDIUM，并给出拦截层命中位置）。",
    "DSH-PI-019 只检查 profile node_modules 一层符号链接指向的 linked root 包；"
    "更深层的传递依赖（依赖的依赖）不做递归完整性证明。",
    "运行时取证依赖 <dsh-home>/logs/startup-*.log：日志若已轮转/清理，"
    "『已由运行时复现』标记会缺失，此时结论只是静态推断。",
    "DSH-PI-013 的严重度依赖‘影子条目是否改变了 disabled/name/config’；"
    "如果影子插入正是作者意图（用 insert 覆盖 bundle 行），它依然是隐式写法："
    "被影子覆盖的行成为死配置，后续编辑那一行不会有效果。",
    "补丁分析只针对单个补丁文件（默认 <profile>/cordis.patch.yml）；"
    "bundle 层与 --patch 叠加层的补丁文件不在审计范围内。",
    "环境相关：本检查器从 --dsh-install 目录解析裸包名（DSH 运行时用 "
    "internal ESM loader + ctx.baseUrl）。若宿主的解析路径与假设不同，"
    "DSH-PI-007 可能出现假阳性——可对照 --dump-config 的 name 字段人工确认。",
]


# --------------------------------------------------------------------------- #
# YAML 节点工具（保留行号/列号，处理 !!js 标签，检测重复键）
# --------------------------------------------------------------------------- #


class JsExpr(str):
    """``!!js`` 表达式标量（保持源码文本）。"""

    __slots__ = ()


class YamlError(Exception):
    pass


def _scalar(node: Any) -> Any:
    tag = node.tag
    val = node.value
    if tag == JS_TAG:
        return JsExpr(val)
    if tag.endswith(":null"):
        return None
    if tag.endswith(":bool"):
        return val.lower() in ("true", "yes", "on")
    if tag.endswith(":int"):
        try:
            return int(val)
        except ValueError:
            return val
    if tag.endswith(":float"):
        try:
            return float(val)
        except ValueError:
            return val
    return val


def to_py(node: Any) -> Any:
    """节点 -> 普通 python 值（丢弃行号）。"""
    if isinstance(node, yaml.ScalarNode):
        return _scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return [to_py(x) for x in node.value]
    if isinstance(node, yaml.MappingNode):
        out: Dict[Any, Any] = {}
        for k, v in node.value:
            out[_scalar(k)] = to_py(v)
        return out
    return None


def mapping_pairs(node: Any) -> List[Tuple[Any, Any]]:
    if isinstance(node, yaml.MappingNode):
        return list(node.value)
    return []


def node_line(node: Any) -> Optional[int]:
    if node is None or not hasattr(node, "start_mark") or node.start_mark is None:
        return None
    return int(node.start_mark.line) + 1


def node_col(node: Any) -> Optional[int]:
    if node is None or not hasattr(node, "start_mark") or node.start_mark is None:
        return None
    return int(node.start_mark.column)


def duplicate_keys(node: Any) -> List[Tuple[str, int, int]]:
    """同一 mapping 内重复键 -> [(key, 首次行, 重复行), ...]（递归）。"""
    found: List[Tuple[str, int, int]] = []
    if isinstance(node, yaml.MappingNode):
        seen: Dict[str, int] = {}
        for k, v in node.value:
            key = _scalar(k)
            if isinstance(key, str):
                line = node_line(k) or 0
                if key in seen:
                    found.append((key, seen[key], line))
                else:
                    seen[key] = line
            found.extend(duplicate_keys(v))
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            found.extend(duplicate_keys(item))
    return found


def load_yaml_nodes(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return yaml.compose(fh.read(), Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise YamlError(f"{path}: {exc}") from exc


# --------------------------------------------------------------------------- #
# 数据模型
# --------------------------------------------------------------------------- #


@dataclass
class Row:
    """组合树中的一个条目。"""

    id: Optional[str]
    name: Optional[str]
    disabled: Any = None
    group: bool = False
    isolate: Dict[str, Any] = field(default_factory=dict)
    line: Optional[int] = None
    col: Optional[int] = None
    scope: str = "root"
    tree: str = "root"                 # root | preset:<presetId> | group:<path>
    path: List[str] = field(default_factory=list)
    ancestors: List["Row"] = field(default_factory=list)
    fields: Dict[str, Any] = field(default_factory=dict)
    children: List["Row"] = field(default_factory=list)   # preset plugins / group config
    child_kind: Optional[str] = None                      # "plugins" | "group"
    parent_preset: Optional[str] = None
    #: 该行来自哪一层补丁（dump 里的 `# == <layer>` 标记）
    layer: Optional[str] = None
    layer_dir: Optional[Path] = None

    @property
    def is_container(self) -> bool:
        """preset / group 这类"容器行"：同模块多实例是设计使然。"""
        return bool(self.group) or self.child_kind == "plugins"

    @property
    def is_builtin(self) -> bool:
        return bool(self.name) and self.name.startswith(BUILTIN_PREFIX)

    def own_disabled(self) -> bool:
        return bool(self.disabled) and not isinstance(self.disabled, JsExpr)

    def disabled_kind(self) -> str:
        if isinstance(self.disabled, JsExpr):
            return "expr"
        if self.disabled is None:
            return "unset"
        return "literal" if self.disabled else "literal-false"

    def effective_disabled(self) -> bool:
        """自身或任一祖先（同树内 group / preset 行）禁用。"""
        if self.own_disabled():
            return True
        for anc in self.ancestors:
            if anc.own_disabled():
                return True
        return False

    def disabled_uncertain(self) -> bool:
        """链路里存在 !!js 表达式 ⇒ 静态不可判定。"""
        if isinstance(self.disabled, JsExpr):
            return True
        return any(isinstance(a.disabled, JsExpr) for a in self.ancestors)

    def label(self) -> str:
        return f"{self.id or '<no-id>'} ({self.name or '<no-name>'})"


@dataclass
class Scope:
    key: str
    kind: str                 # root | preset | group
    rows: List[Row] = field(default_factory=list)

    @property
    def is_preset(self) -> bool:
        return self.kind == "preset"


@dataclass
class Finding:
    rule: str
    severity: str
    title: str
    detail: str
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    recommendation: str = ""
    scope: Optional[str] = None

    def to_json(self) -> Dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "scope": self.scope,
            "evidence": self.evidence,
            "recommendation": self.recommendation,
        }


class Context:
    """检查器上下文：dump 文本、行索引、findings。"""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.findings: List[Finding] = []
        self.notes: List[str] = []
        self.dump_text: str = ""
        self.dump_path: Optional[str] = None
        self.dump_source: str = "unknown"
        self.base_text: Optional[str] = None
        self.base_source: Optional[str] = None
        self.rows: List[Row] = []
        self.scopes: Dict[str, Scope] = {}
        self.commands: List[Dict[str, Any]] = []
        #: 源码扫描缓存（service 名 / import 说明符 / 包文件列表）
        self.svc_cache: Dict[str, List[str]] = {}

    # -- findings ---------------------------------------------------------- #
    def default_bases(self) -> List[Path]:
        """裸包名的候选解析 base（原生 + DSH interception layer）。

        顺序有意为之：profile 目录（本 profile 自己的插件）→ DSH 安装目录
        （权威 0.2 安装）→ `<profileParent>`（拦截层，可能是 0.1 时代的旧安装）。
        把安装目录放在拦截层之前，避免旧安装里的同名包遮蔽 0.2 的包。
        """
        cands = [
            self.args.profile_dir,
            self.args.dsh_install,
            self.args.profile_dir.parent,            # <profileParent>/node_modules 拦截层
        ]
        out: List[Path] = []
        for c in cands:
            if c not in out:
                out.append(c)
        return out

    def interception_hit(self, name: str) -> Optional[str]:
        """该包名是否被 DSH 的 interception layer 覆盖（缓存子进程结果）。"""
        if not hasattr(self, "_interception"):
            self._interception = {}
        if name in self._interception:
            return self._interception[name]
        res = resolve_names(self, {name: [str(b) for b in self.default_bases()]}, tag="resolve-interception")
        info = res.get(name) or {}
        hit = str(info.get("base")) if info.get("path") else None
        self._interception[name] = hit
        return hit

    def log_corroboration(self, needle: str, max_logs: int = 4) -> Optional[Dict[str, Any]]:
        """在最近的启动日志里找该 specifier 的模块解析失败记录。"""
        logs_dir = Path(self.args.logs_dir)
        if not logs_dir.is_dir():
            return None
        try:
            logs = sorted(logs_dir.glob("startup-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            return None
        for log in logs[:max_logs]:
            try:
                with log.open("r", encoding="utf-8", errors="replace") as fh:
                    for i, line in enumerate(fh, 1):
                        if needle in line and ("Cannot find package" in line or "ERR_MODULE_NOT_FOUND" in line):
                            return {"file": str(log), "line": i, "snippet": line.strip()[:200]}
            except OSError:
                continue
        return None

    def add(
        self,
        rule: str,
        severity: str,
        title: str,
        detail: str,
        evidence: Optional[List[Dict[str, Any]]] = None,
        recommendation: str = "",
        scope: Optional[str] = None,
    ) -> None:
        self.findings.append(
            Finding(
                rule=rule,
                severity=severity,
                title=title,
                detail=detail,
                evidence=evidence or [],
                recommendation=recommendation,
                scope=scope,
            )
        )

    def note(self, text: str) -> None:
        self.notes.append(text)

    # -- dump text --------------------------------------------------------- #
    def source_lines(self, file_kind: str = "dump") -> List[str]:
        if file_kind == "patch":
            p = self.args.patch_file
            try:
                return p.read_text(encoding="utf-8").splitlines()
            except OSError:
                return []
        if file_kind == "base":
            return (self.base_text or "").splitlines()
        return self.dump_text.splitlines()

    def snippet(self, line: Optional[int], span: int = 1, file_kind: str = "dump") -> str:
        if line is None:
            return ""
        lines = self.source_lines(file_kind)
        if 1 <= line <= len(lines):
            chunk = lines[line - 1 : line - 1 + max(1, span)]
            return "\n".join(chunk)
        return ""

    def ev(self, file_kind: str, line: Optional[int], note: str = "", span: int = 1) -> Dict[str, Any]:
        if file_kind == "patch":
            file_name = str(self.args.patch_file)
        elif file_kind == "base":
            file_name = f"{self.base_source or 'base dump'}"
        else:
            file_name = f"{self.dump_source}"
        return {
            "file": file_name,
            "line": line,
            "note": note,
            "snippet": self.snippet(line, span, file_kind),
        }


# --------------------------------------------------------------------------- #
# dump-config / 子进程
# --------------------------------------------------------------------------- #


def run_cmd(cmd: Sequence[str], cwd: Path, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(cmd),
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
        check=False,
    )


def dsh_binary(args: argparse.Namespace) -> Optional[Path]:
    cand = Path(args.dsh_install) / "node_modules" / ".bin" / "dsh"
    if cand.exists():
        return cand
    which = shutil.which("dsh")
    return Path(which) if which else None


def dump_config(ctx: Context, extra_patches: Sequence[str], default: bool = False, timeout: int = 300) -> str:
    args = ctx.args
    binary = dsh_binary(args)
    if binary is None:
        raise YamlError("找不到 dsh 可执行文件（--dsh-install/node_modules/.bin/dsh）")
    cmd = [str(binary), "--profile", args.profile]
    for p in extra_patches:
        cmd += ["--patch", str(p)]
    cmd.append("--dump-default-config" if default else "--dump-config")
    proc = run_cmd(cmd, Path(args.dsh_install), timeout=timeout)
    ctx.commands.append(
        {
            "cmd": " ".join(cmd),
            "cwd": str(Path(args.dsh_install)),
            "exit": proc.returncode,
            "stdout_bytes": len(proc.stdout or ""),
            "stderr_head": (proc.stderr or "").strip().splitlines()[:3],
        }
    )
    if proc.returncode != 0:
        raise YamlError(f"{' '.join(cmd)} 退出码 {proc.returncode}: {(proc.stderr or '')[:400]}")
    return proc.stdout


# --------------------------------------------------------------------------- #
# 组合树解析（带行号）
# --------------------------------------------------------------------------- #


def parse_dump(ctx: Context, text: str, source: str) -> Tuple[List[Row], Dict[str, Scope]]:
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if root is None:
        raise YamlError(f"{source}: 组合结果为空")
    if not isinstance(root, yaml.SequenceNode):
        raise YamlError(f"{source}: 顶层不是条目列表")
    rows: List[Row] = []
    scopes: Dict[str, Scope] = {"root": Scope(key="root", kind="root")}
    scopes["root"].rows = walk_rows(root.value, rows, scopes, scope_key="root", tree="root",
                                    ancestors=[], parent_preset=None)
    assign_layers(text, rows)
    return rows, scopes


RE_LAYER_MARK = re.compile(r"^# == (.+?)\s*$")


def layer_markers(text: str) -> List[Tuple[int, str]]:
    """dump 里的层标记 -> [(行号, 层标识)]。`@x, patched by y` 取前半段。"""
    out: List[Tuple[int, str]] = []
    for i, line in enumerate(text.splitlines(), 1):
        m = RE_LAYER_MARK.match(line)
        if not m:
            continue
        spec = m.group(1).strip()
        spec = re.sub(r",\s*patched by .*$", "", spec).strip()
        out.append((i, spec))
    return out


def assign_layers(text: str, rows: List[Row]) -> None:
    marks = layer_markers(text)
    if not marks:
        return
    marks.sort()
    for row in rows:
        if row.line is None:
            continue
        current = None
        for line, spec in marks:
            if line <= row.line:
                current = spec
            else:
                break
        row.layer = current


def row_children_lists(node: Any) -> Tuple[Optional[Any], Optional[str]]:
    """返回 (子条目序列节点, 子类型)。preset ⇒ config.plugins；group ⇒ config(列表)。"""
    if not isinstance(node, yaml.MappingNode):
        return None, None
    fields = {_scalar(k): v for k, v in node.value}
    cfg = fields.get("config")
    if isinstance(cfg, yaml.MappingNode):
        for k, v in cfg.value:
            if _scalar(k) == "plugins" and isinstance(v, yaml.SequenceNode):
                return v, "plugins"
        return None, None
    if isinstance(cfg, yaml.SequenceNode):
        grp = fields.get("group")
        if grp is not None and _scalar(grp) is True:
            return cfg, "group"
    return None, None


def walk_rows(
    seq: Sequence[Any],
    rows_out: List[Row],
    scopes: Dict[str, Scope],
    scope_key: str,
    tree: str,
    ancestors: List[Row],
    parent_preset: Optional[str],
) -> List[Row]:
    out: List[Row] = []
    for item in seq:
        if not isinstance(item, yaml.MappingNode):
            continue
        fields: Dict[str, Any] = {}
        for k, v in item.value:
            fields[_scalar(k)] = to_py(v)
        # 记录 !!js 的原始形态（to_py 已转成 JsExpr，保序）
        rid = fields.get("id")
        rid = rid if isinstance(rid, str) else None
        name = fields.get("name")
        name = name if isinstance(name, str) else None
        grp_raw = fields.get("group")
        isolate = fields.get("isolate")
        row = Row(
            id=rid,
            name=name,
            disabled=fields.get("disabled"),
            group=bool(grp_raw is True),
            isolate=isolate if isinstance(isolate, dict) else {},
            line=node_line(item),
            col=node_col(item),
            scope=scope_key,
            tree=tree,
            path=[*(a.id or "?" for a in ancestors), rid or "?"],
            ancestors=list(ancestors),
            fields=fields,
            parent_preset=parent_preset,
        )
        row.child_kind = None
        child_seq, child_kind = row_children_lists(item)
        out.append(row)
        rows_out.append(row)

        if child_seq is not None:
            row.child_kind = child_kind
            if child_kind == "plugins":
                sub_tree = f"preset:{rid}"
                sub_scope = f"preset:{rid}"
                scopes.setdefault(sub_scope, Scope(key=sub_scope, kind="preset"))
                row.children = walk_rows(
                    child_seq.value,
                    rows_out,
                    scopes,
                    scope_key=sub_scope,
                    tree=sub_tree,
                    ancestors=[row],
                    parent_preset=rid,
                )
                scopes[sub_scope].rows = row.children
                # preset 行同时属于顶层作用域，其子条目属于独立树
            else:  # group
                sub_scope = f"group:{':'.join(x for x in row.path)}"
                scopes.setdefault(sub_scope, Scope(key=sub_scope, kind="group"))
                row.children = walk_rows(
                    child_seq.value,
                    rows_out,
                    scopes,
                    scope_key=sub_scope,
                    tree=tree,
                    ancestors=[*ancestors, row],
                    parent_preset=parent_preset,
                )
                scopes[sub_scope].rows = row.children
    return out


# --------------------------------------------------------------------------- #
# 模块解析
# --------------------------------------------------------------------------- #


def resolve_names(
    ctx: Context, jobs: Dict[str, List[str]], tag: str = "resolve"
) -> Dict[str, Dict[str, Any]]:
    """批量解析裸包名，每个名字可以有自己的候选 base 列表（按顺序尝试）。

    DSH 的裸包名解析 = 原生解析 + app-boot 的 "interception layer"：
    插件模块（profile 树内或 linked root）发出的裸包请求会按
    `<profileParent>/node_modules` / profile 的 node_modules / 安装目录逐层补上
    （见 dsh-app-boot `findInterceptionLayer` / `computeProfileLayer` 的注释）。
    这里为每一行按其所在补丁层给出候选 base，尽量贴近真实路由。
    """
    names = sorted(n for n in jobs if n and not n.startswith(BUILTIN_PREFIX))
    out: Dict[str, Dict[str, Any]] = {}
    node = shutil.which("node")
    if node is None or not names:
        for n in names:
            out[n] = {"path": None, "raw": None, "error": "node 不可用，跳过解析"}
        return out
    default_bases = ctx.default_bases()
    payload = {n: [str(b) for b in jobs[n]] or [str(b) for b in default_bases] for n in names}
    script = r"""
const fs = require("fs");
const { createRequire } = require("module");
const jobs = JSON.parse(process.argv[1]);
const out = {};
for (const [n, bases] of Object.entries(jobs)) {
  let resolved = null, error = null, used = null;
  for (const b of bases) {
    try {
      const req = createRequire(b.replace(/\/$/, "") + "/__dsh_probe__.js");
      resolved = req.resolve(n);
      used = b;
      error = null;
      break;
    } catch (e) {
      error = (e && (e.code || e.message)) ? String(e.code || e.message) : String(e);
    }
  }
  let real = null;
  if (resolved) { try { real = fs.realpathSync(resolved); } catch { real = resolved; } }
  out[n] = { path: real, raw: resolved, error: resolved ? null : error, base: used };
}
process.stdout.write(JSON.stringify(out));
"""
    try:
        proc = run_cmd(
            [node, "-e", script, json.dumps(payload)],
            ctx.args.profile_dir,
            timeout=240,
        )
    except subprocess.TimeoutExpired:
        for n in names:
            out[n] = {"path": None, "raw": None, "error": "模块解析超时"}
        return out
    ctx.commands.append(
        {
            "cmd": f"node -e <{tag}: {len(names)} specifiers, {len({b for v in payload.values() for b in v})} bases>",
            "cwd": str(ctx.args.profile_dir),
            "exit": proc.returncode,
            "stderr_head": (proc.stderr or "").strip().splitlines()[:2],
        }
    )
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        for n in names:
            out[n] = {"path": None, "raw": None, "error": f"解析子进程失败 rc={proc.returncode}"}
        return out
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        for n in names:
            out[n] = {"path": None, "raw": None, "error": "解析子进程输出不可解析"}
    return out


def build_resolution(ctx: Context) -> Dict[str, Dict[str, Any]]:
    """两层解析：先定每个补丁层的目录，再按行给出候选 base。"""
    # 1) 层目录
    layer_specs = sorted({r.layer for r in ctx.rows if r.layer})
    layer_bases: Dict[str, List[str]] = {}
    pkg_specs = [s for s in layer_specs if s and not s.endswith((".yml", ".yaml", ".json"))]
    resolved_layers = resolve_names(
        ctx, {s: [str(b) for b in ctx.default_bases()] for s in pkg_specs}, tag="resolve-layers"
    ) if pkg_specs else {}
    for spec in layer_specs:
        if spec is None:
            continue
        if spec.endswith((".yml", ".yaml", ".json")):
            d = Path(spec).parent
        else:
            info = resolved_layers.get(spec) or {}
            raw = info.get("path") or info.get("raw")
            d = package_root_for(Path(raw)) if raw else None
            if d is None:
                d = ctx.args.profile_dir
        layer_bases[spec] = [str(d)]
        for row in ctx.rows:
            if row.layer == spec:
                row.layer_dir = d
    # 2) 每行的候选 base：本层目录 -> profile 目录 -> profile 拦截层 -> 安装目录
    #    `@deepseek-ai/*` 是 DSH 自己的包族，路由上属于 installation 范围，
    #    必须优先在安装目录解析（否则会命中拦截层里的旧版残留）。
    jobs: Dict[str, List[str]] = {}
    for row in ctx.rows:
        if not row.name or row.name.startswith(BUILTIN_PREFIX):
            continue
        if local_path_for(ctx, row.name) is not None:
            continue
        base_list = [str(b) for b in ctx.default_bases()]
        if row.name.startswith("@deepseek-ai/"):
            # DSH 自己的包族：安装目录优先。否则会顺着 profile 树向上命中
            # `<profileParent>/node_modules` 里的旧版残留（本机实测是 0.1 安装）。
            base_list = [str(ctx.args.dsh_install)] + [b for b in base_list if b != str(ctx.args.dsh_install)]
        if row.layer and row.layer in layer_bases:
            if row.name.startswith("@deepseek-ai/"):
                base_list = base_list[:2] + layer_bases[row.layer] + base_list[2:]
            else:
                base_list = layer_bases[row.layer] + base_list
        merged: List[str] = []
        for b in base_list:
            if b not in merged:
                merged.append(b)
        prev = jobs.get(row.name)
        if prev is None:
            jobs[row.name] = merged
        else:  # 同一个名字在不同层：合并候选，本层优先
            jobs[row.name] = merged + [b for b in prev if b not in merged]
    return resolve_names(ctx, jobs, tag="resolve-entries")



def local_path_for(ctx: Context, name: str) -> Optional[Path]:
    if name.startswith("file://"):
        return Path(name[len("file://") :])
    if name.startswith("./") or name.startswith("../"):
        return (ctx.args.profile_dir / name).resolve()
    if name.startswith("/"):
        return Path(name)
    return None


def package_root_for(path: Path) -> Optional[Path]:
    """向上找最近的 package.json 目录。"""
    cur = path if path.is_dir() else path.parent
    for _ in range(12):
        if (cur / "package.json").is_file():
            return cur
        if cur.parent == cur:
            return None
        cur = cur.parent
    return None


def iter_symlinks(root: Path, max_entries: int = 4000) -> Iterable[Tuple[Path, str]]:
    """列出一层/两层 node_modules 下的符号链接（含 @scope/*）。"""
    base = root / "node_modules"
    if not base.is_dir():
        return
    count = 0
    for entry in sorted(base.iterdir()):
        count += 1
        if count > max_entries:
            return
        if entry.name.startswith("@"):
            if not entry.is_dir():
                continue
            for sub in sorted(entry.iterdir()):
                if sub.is_symlink():
                    yield sub, os.readlink(sub)
        elif entry.is_symlink():
            yield entry, os.readlink(entry)


# --------------------------------------------------------------------------- #
# service 名提取
# --------------------------------------------------------------------------- #


def package_source_files(entry_path: Path) -> List[Path]:
    """一个包的入口文件 + lib/、src/、dist/ 下的源码文件（去重、跳过超大文件）。"""
    files: List[Path] = []
    if entry_path.is_file():
        files.append(entry_path)
    pkg_root = package_root_for(entry_path)
    if pkg_root is not None:
        for sub in ("lib", "src", "dist"):
            d = pkg_root / sub
            if not d.is_dir():
                continue
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.suffix in TEXT_EXT and not any(part in SKIP_DIRS for part in p.parts):
                    files.append(p)
    out: List[Path] = []
    seen: set = set()
    for f in files:
        if f in seen:
            continue
        seen.add(f)
        try:
            if f.stat().st_size > 4_000_000:
                continue
        except OSError:
            continue
        out.append(f)
    return out


RE_BARE_IMPORT = re.compile(
    r"""(?:^|[^\w$.])(?:import|export)\s[^;'"]*?from\s*["']([^"']+)["']"""
    r"""|(?:^|[^\w$.])import\s*\(\s*["']([^"']+)["']\s*\)"""
    r"""|(?:^|[^\w$.])require\s*\(\s*["']([^"']+)["']\s*\)""",
    re.M,
)


def imported_specifiers(entry_path: Path, cache: Dict[str, List[str]]) -> List[str]:
    """包源码里真正 import/require 的裸包名（相对/内置/绝对路径除外）。"""
    key = f"imports:{entry_path}"
    if key in cache:
        return cache[key]
    found: set = set()
    for f in package_source_files(entry_path):
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in RE_BARE_IMPORT.finditer(text):
            spec = m.group(1) or m.group(2) or m.group(3)
            if not spec or spec.startswith((".", "/", "node:", "cordis:", "file:")):
                continue
            parts = spec.split("/")
            name = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
            found.add(name)
    cache[key] = sorted(found)
    return cache[key]


def _svc_kebab(svc: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "-", svc).lower()


def service_names_aligned(entry_path: Path, cache: Dict[str, List[str]]) -> List[str]:
    """只保留"与包名对得上"的 service 名。

    为什么需要这个过滤：DSH 的包里有大量**远程客户端代理类**
    （`return class LlmRuntime extends _classSuper { constructor(ctx){ super(ctx,"llm") } }`），
    它们也会出现 `super(ctx, "llm")`，但并不在宿主 realm 注册该 service。
    实测：`@deepseek-ai/dsh-repeat-tool-reminder` 里就有 `super(ctx, "llm")`，
    若不过滤会把 `llm` 误判成被两个条目注册。
    判据：service 名的 kebab 形式出现在包名里，或包内显式写了 `static provide = "X"`。
    """
    key = f"aligned:{entry_path}"
    if key in cache:
        return cache[key]
    pkg_root = package_root_for(entry_path)
    pkg_name = ""
    if pkg_root is not None:
        try:
            pkg_name = json.loads((pkg_root / "package.json").read_text(encoding="utf-8")).get("name") or ""
        except (OSError, json.JSONDecodeError):
            pkg_name = ""
    pkg_squashed = pkg_name.lower().replace("-", "").replace("_", "").replace("@", "").replace("/", "")
    out: List[str] = []
    for svc in extract_services(entry_path, cache):
        kebab = _svc_kebab(svc)
        explicit = False
        for f in package_source_files(entry_path):
            try:
                text = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if re.search(r"""static\s+provide\s*[:=]\s*["']""" + re.escape(svc) + r"""["']""", text):
                explicit = True
                break
        if explicit or kebab in pkg_name.lower() or kebab.replace("-", "") in pkg_squashed:
            out.append(svc)
    cache[key] = out
    return out


def extract_services(entry_path: Path, cache: Dict[str, List[str]]) -> List[str]:
    key = str(entry_path)
    if key in cache:
        return cache[key]
    found: set = set()
    for f in package_source_files(entry_path):
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for rx in (RE_SERVICE_SUPER, RE_SERVICE_PROVIDE):
            found.update(rx.findall(text))
    cache[key] = sorted(found)
    return cache[key]


# --------------------------------------------------------------------------- #
# import 冒烟测试
# --------------------------------------------------------------------------- #


def import_smoke_test(ctx: Context, modules: List[Tuple[str, Optional[str]]]) -> Dict[str, Dict[str, Any]]:
    """modules: [(row_label, url_or_specifier)]；返回 {url: {ok, error}}。"""
    results: Dict[str, Dict[str, Any]] = {}
    targets = [u for _, u in modules if u]
    if not targets:
        return results
    node = shutil.which("node")
    if node is None:
        return results
    script = r"""
(async () => {
  const targets = JSON.parse(process.argv[1]);
  const out = [];
  for (const t of targets) {
    try { await import(t); out.push({ t, ok: true, error: null }); }
    catch (e) { out.push({ t, ok: false, error: (e && e.constructor ? e.constructor.name : "Error") + ": " + String(e && e.message) }); }
  }
  process.stdout.write(JSON.stringify(out));
})();
"""
    try:
        proc = run_cmd([node, "-e", script, json.dumps(sorted(set(targets)))],
                       ctx.args.profile_dir, timeout=ctx.args.import_timeout)
    except subprocess.TimeoutExpired:
        ctx.note(f"import 冒烟测试超时（>{ctx.args.import_timeout}s），DSH-PI-009 结果不完整")
        for t in set(targets):
            results[t] = {"ok": None, "error": "timeout"}
        return results
    ctx.commands.append(
        {
            "cmd": "node -e <import %d modules>" % len(set(targets)),
            "cwd": str(ctx.args.profile_dir),
            "exit": proc.returncode,
            "stderr_head": (proc.stderr or "").strip().splitlines()[:2],
        }
    )
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        ctx.note(f"import 冒烟测试子进程失败 rc={proc.returncode}")
        return results
    try:
        for item in json.loads(proc.stdout):
            results[item["t"]] = {"ok": item["ok"], "error": item.get("error")}
    except json.JSONDecodeError:
        ctx.note("import 冒烟测试输出不可解析")
    return results


# --------------------------------------------------------------------------- #
# 检查项
# --------------------------------------------------------------------------- #


def name_identity(
    ctx: Context,
    row: Row,
    resolution: Dict[str, Dict[str, Any]],
) -> Tuple[str, str]:
    """返回 (身份键, 人类可读说明)。"""
    name = row.name or ""
    if not name:
        return ("<empty>", "name 为空")
    if name.startswith(BUILTIN_PREFIX):
        return (name, f"builtin {name}")
    local = local_path_for(ctx, name)
    if local is not None:
        try:
            real = str(local.resolve())
        except OSError:
            real = str(local)
        return (real, real)
    info = resolution.get(name) or {}
    if info.get("path"):
        return (str(info["path"]), f"{name} -> {info['path']}")
    return (name, f"{name} (未解析: {info.get('error')})")


def check_duplicate_ids(ctx: Context) -> None:
    for scope in ctx.scopes.values():
        by_id: Dict[str, List[Row]] = {}
        for row in scope.rows:
            if row.id:
                by_id.setdefault(row.id, []).append(row)
        for rid, rows in by_id.items():
            if len(rows) < 2:
                continue
            rule = "DSH-PI-001" if scope.kind == "root" else "DSH-PI-002"
            lines = [r.line for r in rows]
            effective = rows[-1]
            shadowed = rows[:-1]
            diffs: List[str] = []
            for old in shadowed:
                if old.name != effective.name:
                    diffs.append(f"name: {old.name!r} -> {effective.name!r}")
                if (old.disabled or None) != (effective.disabled or None):
                    diffs.append(
                        f"disabled: {old.disabled!r} -> {effective.disabled!r}"
                        f"（原条目 {old.line} 行的 disabled 被静默丢弃）"
                    )
                if old.fields.get("config") != effective.fields.get("config"):
                    diffs.append("config 不同（胜出者整体替换，不做深合并）")
                if old.isolate != effective.isolate:
                    diffs.append(f"isolate: {old.isolate} -> {effective.isolate}")
                if old.fields.get("inject") != effective.fields.get("inject"):
                    diffs.append("inject 不同")
            sev = "HIGH" if any("disabled:" in d or d.startswith("name:") for d in diffs) else "MEDIUM"
            if scope.kind != "root" and sev == "HIGH":
                sev = "MEDIUM"
            detail = (
                f"作用域 {scope.key} 内有 {len(rows)} 个 id 相同的条目（行 {lines}）。"
                "Loader 用 Object.fromEntries 建 id 表（重复 id 后者覆盖前者）"
                "并只 create 一次，因此仅**最后一个**条目会成为活动条目，"
                f"其余 {len(shadowed)} 个条目留在配置里但永不激活（死配置）。"
            )
            if diffs:
                detail += " 差异：" + "；".join(diffs)
            ctx.add(
                rule,
                sev,
                f"重复 id `{rid}`（同作用域 {len(rows)} 次，仅最后一条生效）",
                detail,
                evidence=[ctx.ev("dump", r.line, f"出现 {i + 1}/{len(rows)}") for i, r in enumerate(rows)],
                recommendation=(
                    f"删除行 {shadowed[0].line} 起的重复条目，或在原条目上做原地补丁"
                    f"（`- id: {rid}` + 目标字段），不要用 insert 追加同 id 行；"
                    "原地补丁不会留下死配置。"
                ),
                scope=scope.key,
            )


def check_duplicate_modules(
    ctx: Context, resolution: Dict[str, Dict[str, Any]], svc_cache: Dict[str, List[str]]
) -> None:
    for scope in ctx.scopes.values():
        # 同一 id 的重复行由 DSH-PI-001/002 负责：loader 只 create 一次（最后一行胜出），
        # 这里先按 id 折叠，避免把"影子行"误报成两次实例化。
        effective: Dict[str, Row] = {}
        for row in scope.rows:
            effective[row.id or f"<anon:{row.line}>"] = row
        by_identity: Dict[str, List[Row]] = {}
        for row in effective.values():
            if row.is_builtin and row.name in BUILTIN_GROUP_NAMES:
                continue
            if row.is_container:
                continue  # preset / group 容器：同模块多实例是设计使然
            ident, _ = name_identity(ctx, row, resolution)
            if ident.startswith("<"):
                continue
            by_identity.setdefault(ident, []).append(row)
        for ident, rows in by_identity.items():
            if len(rows) < 2:
                continue
            ids = {r.id for r in rows}
            enabled = [r for r in rows if not r.effective_disabled()]
            uncertain = [r for r in rows if r.disabled_uncertain()]
            label = rows[0].name
            if len(enabled) >= 2:
                services: List[str] = []
                if Path(ident).exists():
                    services = service_names_aligned(Path(ident), svc_cache)
                if services:
                    sev = "HIGH"
                    msg = (
                        f"同一模块被实例化 {len(enabled)} 次，而它会注册 service "
                        f"{services}（`super(ctx, name)`）：同作用域第二次 provide 会抛 "
                        "`service \"x\" has been registered at <...>`，该条目启动时静默不激活。"
                    )
                    rec = ("只保留一个 id；确实需要多实例时，给它们不同的 `isolate` realm "
                           f"（如 `isolate: {{{services[0]}: true}}`），或让其中一个不注册 service。")
                else:
                    sev = "LOW"
                    msg = (
                        "同一模块被实例化多次，但扫描其源码没有发现 service 注册"
                        "（无 `super(ctx, name)` / `static provide`）⇒ 这是 DSH 里"
                        "「同一个工具包用不同 id + 不同 config 暴露多次」的常见写法，"
                        "通常无害；只有当该包以后开始注册 service 时才会变成冲突。"
                    )
                    rec = "确认这是有意为之（同包不同 config）；上一条 DSH-PI-010 会盯 service 冲突。"
                ctx.add(
                    "DSH-PI-003",
                    sev,
                    f"同一模块被 {len(ids)} 个不同 id 重复注册：{label}",
                    f"作用域 {scope.key} 内，模块 {ident} 被 id {sorted(x for x in ids if x)} "
                    f"分别注册（行 {[r.line for r in rows]}），且都处于 enabled 状态。" + msg,
                    evidence=[ctx.ev("dump", r.line, f"id={r.id}") for r in rows],
                    recommendation=rec,
                    scope=scope.key,
                )
            else:
                ctx.add(
                    "DSH-PI-004",
                    "LOW" if not uncertain else "MEDIUM",
                    f"同一模块多次出现且启用状态不对称：{label}",
                    f"作用域 {scope.key} 内 {ident} 出现 {len(rows)} 次 "
                    f"（行 {[r.line for r in rows]}），其中 enabled {len(enabled)} 个。"
                    "多数情况下这是「一个跑、一个备用」的写法，无害；但被 disabled 的那条"
                    "如果以后被启用，就会踩到 DSH-PI-003/010。",
                    evidence=[ctx.ev("dump", r.line, f"disabled={r.disabled!r}") for r in rows],
                    recommendation="确认这是有意的备用行；否则删除或加注释说明。",
                    scope=scope.key,
                )


def walk_subtree(row: Row) -> Iterable[Row]:
    """一个容器行及其所有后代（preset 子树里的 group 嵌套也要覆盖）。"""
    yield row
    for child in row.children:
        yield from walk_subtree(child)


def check_preset_vs_top(ctx: Context, resolution: Dict[str, Dict[str, Any]]) -> None:
    top_rows = ctx.scopes["root"].rows
    top_by_identity: Dict[str, List[Row]] = {}
    for row in top_rows:
        ident, _ = name_identity(ctx, row, resolution)
        if ident.startswith("<"):
            continue
        top_by_identity.setdefault(ident, []).append(row)

    # 整个 preset 子树（含 group 嵌套行）都算 preset 侧
    preset_hits: Dict[str, Dict[str, List[Row]]] = {}
    for scope in ctx.scopes.values():
        if not scope.is_preset:
            continue
        for top in scope.rows:
            for row in walk_subtree(top):
                ident, _ = name_identity(ctx, row, resolution)
                if ident in top_by_identity:
                    preset_hits.setdefault(ident, {}).setdefault(scope.key, []).append(row)
    for ident, per_preset in sorted(preset_hits.items()):
        top = top_by_identity[ident]
        presets = sorted(per_preset)
        preset_rows = [r for rows in per_preset.values() for r in rows]
        label = top[0].name
        top_enabled = [r for r in top if not r.effective_disabled()]
        preset_enabled = [r for r in preset_rows if not r.effective_disabled()]
        inverted = bool(top_enabled) != bool(preset_enabled)
        cfg_top = [r.fields.get("config") for r in top if r.fields.get("config") is not None]
        cfg_preset = [r.fields.get("config") for r in preset_rows if r.fields.get("config") is not None]
        cfg_differs = bool(cfg_top) and bool(cfg_preset) and cfg_top != cfg_preset
        sev = "MEDIUM" if (inverted or cfg_differs) else "LOW"
        note = "两个作用域各自实例化该模块（preset 走 PresetTree，服务作用域不同），"
        note += "因此通常不会触发重复注册；风险在于行为分叉：改顶层那行不影响 preset 里的副本，"
        note += "反之亦然。"
        if inverted:
            note += " 当前两者启用状态相反（顶层 %s / preset %s），" % (
                "enabled" if top_enabled else "disabled",
                "enabled" if preset_enabled else "disabled",
            )
            note += "很容易让人以为改一处即可全局生效。"
        if cfg_differs:
            note += " 两侧 config 不一致。"
        ctx.add(
            "DSH-PI-005",
            sev,
            f"同一模块同时在 preset 子条目与顶层出现：{label}",
            f"{ident} 出现在顶层（行 {[r.line for r in top]}）以及 "
            f"{len(presets)} 个 preset 的 plugins 子树里（parent preset: "
            f"{', '.join(p.replace('preset:', '') for p in presets[:6])}"
            f"{' …' if len(presets) > 6 else ''}）。" + note,
            evidence=(
                [ctx.ev("dump", r.line, f"顶层 id={r.id} disabled={r.disabled!r}") for r in top]
                + [
                    ctx.ev("dump", r.line, f"preset={r.parent_preset} id={r.id} disabled={r.disabled!r}")
                    for r in preset_rows[:8]
                ]
            ),
            recommendation=(
                "明确该模块的归属层：要全局生效就只留顶层条目；要按 preset 生效就只留 preset 行。"
                "两边都留时，请在两侧都写注释说明哪一侧是权威，避免后续单边修改。"
            ),
            scope="cross",
        )


def check_paths_and_modules(ctx: Context, resolution: Dict[str, Dict[str, Any]]) -> None:
    seen_bad: set = set()
    for row in ctx.rows:
        name = row.name
        if not name or name.startswith(BUILTIN_PREFIX):
            continue
        if row.effective_disabled():
            continue
        local = local_path_for(ctx, name)
        if local is not None:
            if not local.exists():
                key = ("missing", str(local))
                if key in seen_bad:
                    continue
                seen_bad.add(key)
                ctx.add(
                    "DSH-PI-006",
                    "CRITICAL",
                    f"本地插件路径不存在：{name}",
                    f"行 {row.line} 的条目 {row.label()} 指向 {local}，该路径不存在。"
                    "Loader 的 import 会失败，条目静默不激活（只有一行 `did not activate` 警告），"
                    "功能整体缺失。",
                    evidence=[ctx.ev("dump", row.line, "条目")],
                    recommendation=f"修正路径，或把不存在的条目从 profile 移除。期望文件：{local}",
                    scope=row.scope,
                )
                continue
            if not os.access(local, os.R_OK):
                ctx.add(
                    "DSH-PI-006",
                    "HIGH",
                    f"本地插件路径不可读：{name}",
                    f"{local} 存在但当前用户不可读，import 会失败。",
                    evidence=[ctx.ev("dump", row.line, "条目")],
                    recommendation="修正文件权限 (chmod a+r) 或属主。",
                    scope=row.scope,
                )
                continue
            continue
        info = resolution.get(name) or {}
        if not info.get("path") and not info.get("raw"):
            key = ("unresolved", name)
            if key in seen_bad:
                continue
            seen_bad.add(key)
            ctx.add(
                "DSH-PI-007",
                "CRITICAL",
                f"模块无法解析：{name}",
                f"行 {row.line} 的条目 {row.label()} 引用的模块在 profile 目录 "
                f"({ctx.args.profile_dir}) 与 DSH 安装目录 ({ctx.args.dsh_install}) 下都解析不到："
                f"{info.get('error')}。启动时该条目 import 失败并静默不激活。",
                evidence=[ctx.ev("dump", row.line, "条目")],
                recommendation=(
                    "确认包名拼写；若为自建插件，用 `dsh plugin --profile "
                    f"{ctx.args.profile} add <path>` 安装，或在 profile 目录下建 node_modules 符号链接。"
                ),
                scope=row.scope,
            )


def check_symlinks(ctx: Context, resolution: Dict[str, Dict[str, Any]]) -> None:
    roots: List[Path] = [ctx.args.profile_dir]
    pkg_roots: set = set()
    for info in resolution.values():
        p = info.get("path")
        if not p:
            continue
        root = package_root_for(Path(p))
        if root is not None:
            pkg_roots.add(root)
    for root in sorted(pkg_roots, key=str):
        if str(root).startswith(str(ctx.args.profile_dir)):
            continue
        roots.append(root)
    seen: set = set()
    for root in roots:
        for link, target in iter_symlinks(root):
            if not Path(link).exists():  # 断链
                real = os.path.realpath(link)
                if real in seen:
                    continue
                seen.add(real)
                ctx.add(
                    "DSH-PI-008",
                    "HIGH",
                    f"node_modules 断链：{link.name}",
                    f"{link} -> {target}，目标不存在（realpath 解析为 {real}）。"
                    "依赖该包的插件 import 时会报 "
                    f"`Cannot find package '{link.name}'`，条目静默不激活。",
                    evidence=[
                        {
                            "file": str(link.parent),
                            "line": None,
                            "note": "符号链接",
                            "snippet": f"{link.name} -> {target}",
                        }
                    ],
                    recommendation=(
                        f"补装缺失的包到链接目标位置（pnpm add {link.name} / 重建 node_modules），"
                        "或删除该断链并让解析落到上层 node_modules。"
                    ),
                    scope="filesystem",
                )


def check_import(ctx: Context, resolution: Dict[str, Dict[str, Any]]) -> None:
    if ctx.args.no_import_check:
        ctx.note("已按 --no-import-check 跳过 DSH-PI-009")
        return
    # 按 id 折叠：只有胜出的那一行会被实例化
    unique_by_url: Dict[str, List[Row]] = {}
    for scope in ctx.scopes.values():
        effective: Dict[str, Row] = {}
        for row in scope.rows:
            effective[row.id or f"<anon:{row.line}>"] = row
        for row in effective.values():
            name = row.name
            if not name or name.startswith(BUILTIN_PREFIX) or row.effective_disabled():
                continue
            local = local_path_for(ctx, name)
            if local is not None:
                if not local.exists():
                    continue
                url = local.as_uri()
            else:
                info = resolution.get(name) or {}
                raw = info.get("path") or info.get("raw")
                if not raw:
                    continue  # 由 DSH-PI-007 报告
                url = Path(raw).as_uri()
            unique_by_url.setdefault(url, []).append(row)

    results = import_smoke_test(ctx, [(url, url) for url in unique_by_url])
    for url, rows in unique_by_url.items():
        res = results.get(url)
        if not res or res.get("ok") is not False:
            continue
        err = str(res.get("error") or "")
        missing = RE_MISSING_PACKAGE.search(err)
        missing_name = missing.group(1) if missing else None
        covered_by = ctx.interception_hit(missing_name) if missing_name else None
        corroborated = ctx.log_corroboration(missing_name) if missing_name else None
        uncertain = any(r.disabled_uncertain() for r in rows) or missing_name is None
        bundler_only = bool(re.search(r'Unknown file extension "\.(css|scss|svg|png)"', err))
        in_install = str(ctx.args.dsh_install) in url
        if covered_by:
            sev = "MEDIUM"
            why = (
                f"不过该依赖能被 DSH 的 interception layer 覆盖（在 {covered_by} 下可解析）："
                "插件模块（profile 树内 / linked root）发出的裸包请求会被路由到 "
                "`<profileParent>/node_modules` 与 profile 的 node_modules，"
                "因此纯 node 的 import 冒烟测试**低估**了真实可解析性（实测 dsh-session-mail 即属此类）。"
                "需要以真实启动日志确认。"
            )
        elif bundler_only:
            sev = "INFO"
            why = (
                "失败原因是 `.css` 这类非 JS 扩展名——该模块是**客户端侧**代码，"
                "由前端 bundler 打包后加载，本来就不该用 node ESM 直接 import；"
                "本条不构成 profile 缺陷，仅说明该行不适合本检查器覆盖。"
            )
        elif in_install:
            sev = "MEDIUM"
            why = (
                "该模块来自 DSH 安装目录（不是 profile 自己的插件），"
                "裸 import 失败也可能是条件导出/环境差异所致，真实性需以启动日志为准。"
            )
        else:
            sev = "MEDIUM" if uncertain else "HIGH"
            why = (
                "该依赖在 profile 目录、profile 拦截层 (`<profileParent>/node_modules`) "
                "与 DSH 安装目录下都解析不到 ⇒ interception 也补不上，真实启动时同一处必然失败。"
            )
        detail = (
            f"{len(rows)} 个条目引用该模块（行 {[r.line for r in rows]}），"
            f"`import('{url}')` 抛错：{err}。" + why +
            " Loader 在 Entry._init 里 catch 后只 log 一行 error 并 return，条目永不激活；"
            "若该条目在 preset 里，preset 挂载会直接抛错"
            "（dsh-agent-preset-registry 的 auditRows）。"
        )
        evidence = [ctx.ev("dump", r.line, f"id={r.id} layer={r.layer}") for r in rows[:6]]
        if corroborated:
            evidence.append(
                {
                    "file": corroborated["file"],
                    "line": corroborated["line"],
                    "note": "运行时启动日志已复现同一失败",
                    "snippet": corroborated["snippet"],
                }
            )
        ctx.add(
            "DSH-PI-009",
            sev,
            f"模块 import 失败：{rows[0].name}",
            detail,
            evidence=evidence,
            recommendation=(
                "按错误信息补齐依赖：缺包 ⇒ 装到该插件自己的 node_modules，"
                "或装到 profile 的 node_modules（interception 层会替你补齐）；"
                "修好后重跑本检查器确认 DSH-PI-009 清空。"
            ),
            scope=rows[0].scope,
        )


RE_MISSING_PACKAGE = re.compile(r"Cannot find package '([^']+)'")


def check_interception_layer(ctx: Context, resolution: Dict[str, Dict[str, Any]]) -> None:
    """`<profileParent>/node_modules` 拦截层里可能残留旧版 DSH 包，遮蔽 0.2 的同名包。"""
    parent_modules = ctx.args.profile_dir.parent / "node_modules"
    if not parent_modules.is_dir():
        return
    install_modules = Path(ctx.args.dsh_install) / "node_modules"
    shadowed: List[Dict[str, str]] = []
    seen: set = set()
    for path in sorted(parent_modules.iterdir()):
        entries: List[Tuple[str, Path]] = []
        if path.name.startswith("@") and path.is_dir():
            for sub in sorted(path.iterdir()):
                entries.append((f"{path.name}/{sub.name}", sub))
        else:
            entries.append((path.name, path))
        for name, link in entries:
            if not link.is_symlink():
                continue
            if name in seen:
                continue
            seen.add(name)
            installed = install_modules / Path(*name.split("/"))
            if not installed.exists():
                continue
            real_parent = Path(os.path.realpath(link))
            real_install = Path(os.path.realpath(installed))
            if real_parent == real_install:
                continue
            shadowed.append(
                {
                    "name": name,
                    "link": str(link),
                    "target": os.readlink(link),
                    "parent_real": str(real_parent),
                    "install_real": str(real_install),
                }
            )
    if not shadowed:
        return
    names = ", ".join(x["name"] for x in shadowed[:8])
    ctx.add(
        "DSH-PI-020",
        "MEDIUM",
        f"profile 拦截层存在旧版同名包（{len(shadowed)} 个）",
        f"{parent_modules} 是 DSH 给插件补依赖用的拦截层；其中 {len(shadowed)} 个包名"
        f"（{names}{' …' if len(shadowed) > 8 else ''}）指向与当前 DSH 安装"
        f"（{install_modules}）**不同的**副本——本机实测是旧版 DSH 的整份残留安装。"
        "DSH 的路由表优先使用 installation 范围内的包，所以多数情况下不会真的被加载；"
        "但凡是没进 installation 路由的名字（自建插件、旧包名、包内子路径），解析会落到这一层，"
        "可能出现「代码是 0.2 的、依赖是 0.1 的」这种最难查的错配。",
        evidence=[
            {
                "file": str(parent_modules),
                "line": None,
                "note": f"{x['name']}: 拦截层 {x['parent_real']} ≠ 安装 {x['install_real']}",
                "snippet": f"{x['link']} -> {x['target']}",
            }
            for x in shadowed[:6]
        ],
        recommendation=(
            f"把 {parent_modules} 里指向旧安装的条目清理掉或重新指向当前安装"
            "（这是 profile 树之外的共享层，操作前先备份并确认没有其它 profile 依赖它）。"
        ),
        scope="filesystem",
    )


def check_linked_root_deps(ctx: Context, resolution: Dict[str, Dict[str, Any]]) -> None:
    """linked root（profile node_modules 指向 profiles 树之外的包）的依赖完整性。

    这是 DSH-PI-008/009 的根因层：linked root 的裸依赖只有在
    (a) 它自己的 node_modules、(b) profile 的 node_modules、(c) 拦截层、
    (d) DSH 安装目录 之一能解析时才可用；否则条目 import 失败。
    """
    seen: set = set()
    for link, target in iter_symlinks(ctx.args.profile_dir):
        real = Path(os.path.realpath(link))
        if not real.exists():
            continue  # 断链由 DSH-PI-008 报告
        if str(real).startswith(str(ctx.args.dsh_install)):
            continue  # 安装目录内的包，依赖由安装目录保证
        pkg_json = real / "package.json"
        if not pkg_json.is_file():
            continue
        try:
            manifest = json.loads(pkg_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        deps = {}
        for key in ("dependencies", "peerDependencies"):
            for name in manifest.get(key) or {}:
                deps[name] = key
        if not deps:
            continue
        # 只关心"源码里真的 import 了"的依赖：peerDependencies 里常有宿主提供、
        # 也根本无法以裸根说明符解析的名字（如 @deepseek-ai/dsh 的根导出）。
        entry_file = None
        for cand in (real / "lib" / "index.mjs", real / "lib" / "index.js",
                     real / "index.js", real / "index.mjs"):
            if cand.is_file():
                entry_file = cand
                break
        if entry_file is None:
            main = manifest.get("main") or manifest.get("module")
            if isinstance(main, str):
                cand = (real / main).resolve()
                if cand.is_file():
                    entry_file = cand
        imported = set(imported_specifiers(entry_file, ctx.svc_cache)) if entry_file else set()
        missing: List[str] = []
        for name in sorted(deps):
            if imported and name not in imported:
                continue
            info = resolution.get(name)
            if info and info.get("path"):
                continue
            if ctx.interception_hit(name):
                continue
            hit_own = resolve_names(ctx, {name: [str(real)]}, tag="resolve-linked-dep").get(name) or {}
            if hit_own.get("path"):
                continue
            missing.append(f"{name} ({deps[name]})")
        if not missing:
            continue
        key = str(real)
        if key in seen:
            continue
        seen.add(key)
        corroborated = ctx.log_corroboration(missing[0].split(" ")[0])
        ctx.add(
            "DSH-PI-019",
            "HIGH",
            f"linked root 依赖不完整：{manifest.get('name', real.name)}",
            f"{link} -> {real}（profile 之外的 linked root），其 package.json 里声明的依赖 "
            f"{missing} 在插件自身 node_modules、profile 的 node_modules、profile 拦截层 "
            f"({ctx.args.profile_dir.parent}/node_modules) 与 DSH 安装目录下都解析不到。"
            "DSH 的 interception layer 只能补上『缓存层里已有』的名字，补不上这些 ⇒ "
            "引用该插件的条目 import 失败、静默不激活。",
            evidence=[
                {
                    "file": str(pkg_json),
                    "line": None,
                    "note": f"缺失依赖: {', '.join(missing)}",
                    "snippet": f"{link} -> {real}",
                }
            ] + ([{
                "file": corroborated["file"],
                "line": corroborated["line"],
                "note": "运行时启动日志已复现",
                "snippet": corroborated["snippet"],
            }] if corroborated else []),
            recommendation=(
                f"把缺失依赖装进 {real}/node_modules（该插件的真实目录），"
                f"或让它们的名字出现在 {ctx.args.profile_dir}/node_modules 下"
                "（interception 会通过 profile 层补齐）。注意 <profile>/node_modules 里的符号链接"
                "如果指向不存在的目标，等于没装（见 DSH-PI-008）。"
            ),
            scope="filesystem",
        )


def check_service_conflicts(ctx: Context, resolution: Dict[str, Dict[str, Any]], svc_cache: Dict[str, List[str]]) -> None:
    for scope in ctx.scopes.values():
        by_service: Dict[str, List[Tuple[Row, str]]] = {}
        # loader 按 id 建表、只 create 一次 ⇒ 同 id 的重复行不会造成两次注册
        effective: Dict[str, Row] = {}
        for row in scope.rows:
            effective[row.id or f"<anon:{row.line}>"] = row
        enabled_rows = [r for r in effective.values() if not r.effective_disabled()]
        for row in enabled_rows:
            if not row.name or row.name.startswith(BUILTIN_PREFIX) or row.is_container:
                continue
            ident, _ = name_identity(ctx, row, resolution)
            if ident.startswith("<"):
                continue
            path = Path(ident)
            if not path.exists():
                continue
            for svc in service_names_aligned(path, svc_cache):
                by_service.setdefault(svc, []).append((row, ident))
        for svc, hits in sorted(by_service.items()):
            if len(hits) < 2:
                continue
            isolated = [
                (r, i)
                for r, i in hits
                if svc in r.isolate or any(svc in a.isolate for a in r.ancestors)
            ]
            if len(hits) - len(isolated) < 2:
                continue
            sev = "CRITICAL" if scope.kind == "root" else "HIGH"
            if scope.kind == "root":
                detail = (
                    f"顶层作用域（host realm）里有 {len(hits)} 个 enabled 条目注册同一个 serviceName "
                    f"`{svc}`：{[r.label() for r, _ in hits]}。cordis 的 provide 在 "
                    "store 已有同名实现时抛 `service \"x\" has been registered at <...>`，"
                    "后注册的条目不会激活。"
                )
                rec = (
                    f"让其中一个条目不注册该 service（换包/加 disabled），"
                    f"或给它加 `isolate: {{{svc}: true}}` 让它落在独立 realm。"
                )
            else:
                detail = (
                    f"作用域 {scope.key}（preset 子树）里有 {len(hits)} 个 enabled 条目注册同一个 "
                    f"serviceName `{svc}`，且都未声明 isolate：{[r.label() for r, _ in hits]}。"
                    "dsh-agent-preset-registry.mountPreset 会把这种 root-realm 泄漏判为错误 "
                    "（`Preset services require isolate realms: ...`），preset 挂载直接抛错，"
                    "使用该 preset 的 agent 无法创建。"
                )
                rec = (
                    f"把该 service 行放进带 `isolate: {{{svc}: true}}` 的 group（参照 preset 里 "
                    "compaction group 的写法），或删掉重复的一行。"
                )
            ctx.add(
                "DSH-PI-010",
                sev,
                f"serviceName 冲突：`{svc}` 在同作用域被 {len(hits)} 个条目注册",
                detail,
                evidence=[ctx.ev("dump", r.line, f"id={r.id} -> {i}") for r, i in hits],
                recommendation=rec,
                scope=scope.key,
            )


def check_preset_isolate(ctx: Context, resolution: Dict[str, Dict[str, Any]], svc_cache: Dict[str, List[str]]) -> None:
    """preset 子树里注册 service 但缺少 isolate realm 的行（含 group 嵌套行）。"""
    reported: set = set()
    for row in ctx.rows:
        if row.parent_preset is None:
            continue
        if row.effective_disabled() or not row.name or row.name.startswith(BUILTIN_PREFIX):
            continue
        if row.is_container:
            continue
        ident, _ = name_identity(ctx, row, resolution)
        if ident.startswith("<") or not Path(ident).exists():
            continue
        for svc in service_names_aligned(Path(ident), svc_cache):
            if svc in row.isolate or any(svc in a.isolate for a in row.ancestors):
                continue
            key = (svc, ident)
            if key in reported:
                continue
            reported.add(key)
            ctx.add(
                "DSH-PI-011",
                "HIGH",
                f"preset 内注册 service `{svc}` 但缺少 isolate realm",
                f"preset {row.parent_preset} 的条目 {row.label()}（行 {row.line}）注册 service "
                f"`{svc}`，但其所在 group 链上没有 `isolate: {{{svc}: ...}}`。"
                "dsh-agent-preset-registry.mountPreset 的 leakedServices 会把"
                "落在 root isolate 上的 preset service 判为泄漏并抛错，"
                "使用该 preset 的 agent 无法创建。（同一 service 在其它 preset 里已被 isolate "
                "包住，说明这里可能是遗漏。）",
                evidence=[ctx.ev("dump", row.line, f"id={row.id} preset={row.parent_preset}")],
                recommendation=(
                    "按 preset bundle 自己的约定（见 node_modules/@vcompany/dsh-preset-*/cordis.patch.yml "
                    "顶部注释「A service row here MUST sit inside a group carrying an isolate realm」），"
                    f"把该行移入带 `isolate: {{{svc}: true}}` 的 group。"
                ),
                scope=f"preset:{row.parent_preset}",
            )


# --------------------------------------------------------------------------- #
# 补丁文件检查
# --------------------------------------------------------------------------- #


def parse_patch_rows(ctx: Context) -> List[Tuple[Any, Dict[str, Any], int]]:
    node = load_yaml_nodes(ctx.args.patch_file)
    rows: List[Tuple[Any, Dict[str, Any], int]] = []
    if not isinstance(node, yaml.SequenceNode):
        raise YamlError(f"{ctx.args.patch_file}: 顶层不是补丁列表")
    for item in node.value:
        if not isinstance(item, yaml.MappingNode):
            continue
        rows.append((item, {_scalar(k): v for k, v in item.value}, node_line(item) or 0))
    return rows


def check_patch_file(ctx: Context, resolution: Dict[str, Dict[str, Any]]) -> None:
    patch = ctx.args.patch_file
    if not patch.is_file():
        ctx.note(f"未找到补丁文件 {patch}，跳过补丁类检查（DSH-PI-012..018）")
        return

    # --- 重复键 / 未知字段 ------------------------------------------------ #
    node = load_yaml_nodes(patch)
    for key, first, dup in duplicate_keys(node):
        ctx.add(
            "DSH-PI-017",
            "HIGH",
            f"补丁文件内重复键：`{key}`",
            f"{patch} 行 {dup} 再次定义了 `{key}`（首次在行 {first}）。"
            "YAML 后者覆盖前者，先写的那份被静默丢弃——被丢的多半是作者想保留的配置。",
            evidence=[ctx.ev("patch", first, "首次定义"), ctx.ev("patch", dup, "重复定义（生效）")],
            recommendation=f"合并成一个 `{key}`，或改成两条独立条目。",
            scope="patch",
        )

    rows = parse_patch_rows(ctx)
    insert_ids: Dict[str, List[int]] = {}
    base = base_entry_fields(ctx)

    for item, fields, line in rows:
        for key in fields:
            if isinstance(key, str) and key not in PATCH_FIELDS:
                ctx.add(
                    "DSH-PI-018",
                    "MEDIUM",
                    f"补丁行含未知字段 `{key}`",
                    f"{patch} 行 {line} 的键 `{key}` 不在 schema 的 entryMetadata "
                    f"{sorted(ENTRY_FIELDS)} 里。Loader 会忽略它，写这个字段不产生任何效果。",
                    evidence=[ctx.ev("patch", line, "补丁行")],
                    recommendation=f"删除该字段，或改用受支持的字段名（可能想写 {'/'.join(sorted(ENTRY_FIELDS))} 之一）。",
                    scope="patch",
                )

        if "insert" in fields:
            seq = fields["insert"]
            if not isinstance(seq, yaml.SequenceNode):
                continue
            cols = {}
            ids_here: List[str] = []
            for sub in seq.value:
                col = node_col(sub)
                cols.setdefault(col, []).append(node_line(sub))
                if isinstance(sub, yaml.MappingNode):
                    sub_fields = {_scalar(k): to_py(v) for k, v in sub.value}
                    sid = sub_fields.get("id")
                    if isinstance(sid, str):
                        ids_here.append(sid)
                        insert_ids.setdefault(sid, []).append(node_line(sub) or 0)
                        # 影子插入
                        if sid in base:
                            shadow(ctx, sid, sub_fields, node_line(sub) or 0, base[sid])
            if len(cols) > 1:
                ctx.add(
                    "DSH-PI-016",
                    "MEDIUM",
                    "insert 块内兄弟条目缩进不一致",
                    f"{patch} 行 {line} 的 insert 块里，条目缩进列有 {sorted(c for c in cols if c is not None)} "
                    f"（行：{ {c: v for c, v in cols.items()} }）。"
                    "YAML 里缩进列不同意味着父节点可能不同：缩进更深的行会落到上一个条目的 "
                    "config 里，而不是成为同级条目。",
                    evidence=[ctx.ev("patch", line, "insert 块")],
                    recommendation="把该 insert 块内所有条目的 `- id:` 对齐到同一列（当前约定 4 空格 + `- `）。",
                    scope="patch",
                )
            dups = [i for i in set(ids_here) if ids_here.count(i) > 1]
            for dup_id in dups:
                ctx.add(
                    "DSH-PI-012",
                    "HIGH",
                    f"同一 insert 块内重复 id：`{dup_id}`",
                    f"{patch} 行 {line} 的 insert 块里 id `{dup_id}` 出现 {ids_here.count(dup_id)} 次，"
                    "追加后同作用域重复 id ⇒ 后者覆盖前者（DSH-PI-001 的成因）。",
                    evidence=[ctx.ev("patch", line, "insert 块")],
                    recommendation="同一块内只保留一条；确实需要覆盖时改为原地补丁。",
                    scope="patch",
                )
            continue

        # --- 非 insert 补丁 ------------------------------------------------- #
        pid = fields.get("id")
        pid = _scalar(pid) if pid is not None else None
        pname = fields.get("name")
        pname = _scalar(pname) if pname is not None else None
        if not pid:
            ctx.add(
                "DSH-PI-014",
                "HIGH",
                "非 insert 补丁行缺少 id",
                f"{patch} 行 {line} 的补丁既没有 `insert` 也没有 `id`；"
                "app-boot.applyEntryPatches 会 warn `patch: id is required for non-insert patches` 并跳过它，"
                "这条补丁完全无效。",
                evidence=[ctx.ev("patch", line, "补丁行")],
                recommendation="补上目标 `id`，或把它放进 insert 块。",
                scope="patch",
            )
            continue
        composed = composed_entry_fields(ctx, pid)
        if composed is None:
            ctx.add(
                "DSH-PI-014",
                "HIGH",
                f"补丁目标不存在：`{pid}`",
                f"{patch} 行 {line} 的补丁目标是 id `{pid}`，但组合结果里没有这个 id；"
                "applyEntryPatches 会 warn `patch: entry %C not found` 并跳过。"
                "常见原因：bundle 升级后条目改名/移除，或 id 拼写错误。",
                evidence=[ctx.ev("patch", line, "补丁行")],
                recommendation=f"核对目标 id（可能已改名），或删除该补丁行。",
                scope="patch",
            )
            continue
        if pname and composed.get("name") and pname != composed["name"]:
            ctx.add(
                "DSH-PI-014",
                "HIGH",
                f"补丁 name 断言不符：`{pid}`",
                f"{patch} 行 {line} 断言 name 为 `{pname}`，但组合结果里是 "
                f"`{composed['name']}`。applyEntryPatches 会 warn name mismatch 并**整条跳过**该补丁，"
                "附带的所有字段修改都不会生效。",
                evidence=[ctx.ev("patch", line, "补丁行"), ctx.ev("dump", composed.get("_line"), "组合结果")],
                recommendation="同步 name 断言（或删掉 name 字段，只留 id 定位）。",
                scope="patch",
            )
            continue
        # config 整体替换
        base_row = base.get(pid)
        if base_row is not None and isinstance(fields.get("config"), yaml.MappingNode):
            base_cfg = base_row.get("config")
            new_cfg = to_py(fields["config"])
            if isinstance(base_cfg, dict) and isinstance(new_cfg, dict):
                dropped = [k for k in base_cfg if k not in new_cfg]
                if dropped:
                    ctx.add(
                        "DSH-PI-015",
                        "MEDIUM",
                        f"补丁整体替换 config，丢弃字段：`{pid}`",
                        f"{patch} 行 {line} 给 `{pid}` 提供了 config，而 base 层已有的 config 字段 "
                        f"{dropped} 没有出现在补丁里。schema 明确写着 "
                        "`config is replaced wholesale, not deep-merged` ⇒ 这些字段被静默删除。",
                        evidence=[ctx.ev("patch", line, "补丁行")],
                        recommendation=f"把 {dropped} 的取值一并写进补丁 config（保持原值即可）。",
                        scope="patch",
                    )

    for sid, lines in insert_ids.items():
        if len(lines) > 1:
            ctx.add(
                "DSH-PI-012",
                "HIGH",
                f"同一补丁文件内重复 insert id：`{sid}`",
                f"{patch} 里 id `{sid}` 被 insert 了 {len(lines)} 次（行 {lines}），"
                "会追加成同作用域重复 id。",
                evidence=[ctx.ev("patch", ln, "insert") for ln in lines],
                recommendation="合并为一次 insert，或把第二次改成原地补丁。",
                scope="patch",
            )


def shadow(ctx: Context, sid: str, sub_fields: Dict[str, Any], line: int, base_row: Dict[str, Any]) -> None:
    """insert 的 id 已存在于基础树 ⇒ 影子插入。"""
    new_name = sub_fields.get("name")
    old_name = base_row.get("name")
    new_disabled = sub_fields.get("disabled")
    old_disabled = base_row.get("disabled")
    new_cfg = sub_fields.get("config")
    old_cfg = base_row.get("config")
    reasons: List[str] = []
    if new_name != old_name:
        reasons.append(f"name 被换成 {new_name!r}（原 {old_name!r}）")
    if (bool(new_disabled) if not isinstance(new_disabled, JsExpr) else None) != (
        bool(old_disabled) if not isinstance(old_disabled, JsExpr) else None
    ):
        reasons.append(
            f"启用状态被改写：base `disabled: {old_disabled!r}` → 影子行 `disabled: {new_disabled!r}`"
        )
    if new_cfg != old_cfg:
        reasons.append("config 与 base 行不同（影子行整体替换，不做深合并）")
    extra = [k for k in base_row if k not in sub_fields and k not in ("id", "_line", "_source")]
    if extra:
        reasons.append(f"base 行独有的字段被丢弃：{extra}")
    if new_name != old_name:
        sev = "HIGH"
    elif any("启用状态被改写" in r for r in reasons):
        sev = "HIGH"
    elif reasons:
        sev = "MEDIUM"
    else:
        sev = "LOW"
    ctx.add(
        "DSH-PI-013",
        sev,
        f"影子插入：id `{sid}` 已存在于基础树",
        f"{ctx.args.patch_file} 行 {line} 用 `insert` 追加了 id `{sid}`，"
        f"而 bundle 层（默认 profile 树）行 {base_row.get('_line')} 已有同 id 条目。"
        "insert 语义是 append，不做去重：组合结果里会出现两行同 id，"
        "Loader 建 id 表时后者覆盖前者 ⇒ **只有影子行生效**，原条目与其字段成为死配置。"
        + (" 影响：" + "；".join(reasons) if reasons else ""),
        evidence=[
            ctx.ev("base", base_row.get("_line"), "基础树（bundle 层）原条目"),
            ctx.ev("patch", line, "用户层 insert 行（实际生效）"),
        ],
        recommendation=(
            "把 insert 改成原地补丁：`- id: " + sid + "` + 需要覆盖的字段"
            "（原地补丁只替换给出的字段，不会丢 disabled/inject 等）。"
            "若确实要同时保留两行，请给影子行换一个 id。"
        ),
        scope="patch",
    )


# --------------------------------------------------------------------------- #
# 基础树 / 组合结果索引
# --------------------------------------------------------------------------- #


def _index_root_entries(ctx: Context, text: str, source: str) -> Dict[str, Dict[str, Any]]:
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(node, yaml.SequenceNode):
        return out
    for item in node.value:
        if not isinstance(item, yaml.MappingNode):
            continue
        fields = {_scalar(k): to_py(v) for k, v in item.value}
        rid = fields.get("id")
        if isinstance(rid, str):
            fields["_line"] = node_line(item)
            fields["_source"] = source
            out[rid] = fields
    return out


def base_entry_fields(ctx: Context) -> Dict[str, Dict[str, Any]]:
    if ctx.base_text is None:
        return {}
    return _index_root_entries(ctx, ctx.base_text, ctx.base_source or "base")


def composed_entry_fields(ctx: Context, pid: str) -> Optional[Dict[str, Any]]:
    rows = [r for r in ctx.scopes["root"].rows if r.id == pid]
    if not rows:
        return None
    last = rows[-1]
    out = dict(last.fields)
    out["_line"] = last.line
    out["_count"] = len(rows)
    return out


# --------------------------------------------------------------------------- #
# 报告
# --------------------------------------------------------------------------- #


def severity_counts(findings: Sequence[Finding]) -> Dict[str, int]:
    counts = {k: 0 for k in SEV_ORDER}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    return counts


def file_fingerprint(path: Path) -> Dict[str, Any]:
    try:
        st = path.stat()
        data = path.read_bytes()
    except OSError:
        return {"path": str(path), "exists": False}
    return {
        "path": str(path),
        "exists": True,
        "size": st.st_size,
        "mtime": _dt.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds"),
        "sha256": hashlib.sha256(data).hexdigest()[:32],
    }


def build_report(ctx: Context, started: _dt.datetime) -> Dict[str, Any]:
    counts = severity_counts(ctx.findings)
    findings = sorted(
        ctx.findings,
        key=lambda f: (SEV_ORDER.get(f.severity, 9), f.rule, str(f.scope)),
    )
    return {
        "tool": "check-profile-integrity",
        "version": VERSION,
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "elapsed_seconds": round((_dt.datetime.now().astimezone() - started).total_seconds(), 2),
        "read_only": True,
        "target": {
            "profile": ctx.args.profile,
            "dsh_home": str(ctx.args.dsh_home),
            "profile_dir": str(ctx.args.profile_dir),
            "dsh_install": str(ctx.args.dsh_install),
            "patch_file": str(ctx.args.patch_file),
        },
        "snapshot": {
            "dump_sha256": hashlib.sha256(ctx.dump_text.encode("utf-8")).hexdigest()[:32],
            "dump_lines": len(ctx.dump_text.splitlines()),
            "patch_file": file_fingerprint(ctx.args.patch_file),
        },
        "inputs": {
            "dump_source": ctx.dump_source,
            "dump_lines": len(ctx.dump_text.splitlines()),
            "dump_sha256": hashlib.sha256(ctx.dump_text.encode("utf-8")).hexdigest()[:32],
            "base_source": ctx.base_source,
            "base_lines": len((ctx.base_text or "").splitlines()),
            "extra_patches": [str(p) for p in ctx.args.patch],
            "import_check": not ctx.args.no_import_check,
            "commands": ctx.commands,
        },
        "inventory": {
            "rows_total": len(ctx.rows),
            "rows_top_level": len(ctx.scopes["root"].rows),
            "preset_scopes": sum(1 for s in ctx.scopes.values() if s.kind == "preset"),
            "group_scopes": sum(1 for s in ctx.scopes.values() if s.kind == "group"),
            "unique_ids": len({r.id for r in ctx.rows if r.id}),
        },
        "summary": {
            "counts": counts,
            "high_or_critical": sum(counts.get(s, 0) for s in FAIL_SEVERITIES),
            "exit_code": 1 if sum(counts.get(s, 0) for s in FAIL_SEVERITIES) else 0,
            "rules_fired": sorted({f.rule for f in ctx.findings}),
        },
        "findings": [f.to_json() for f in findings],
        "notes": ctx.notes,
        "limitations": LIMITATION_NOTES,
    }


def print_summary(ctx: Context, report: Dict[str, Any], out_path: Path) -> None:
    counts = report["summary"]["counts"]
    print("=" * 78)
    print(f"DSH profile 完整性检查 — profile={ctx.args.profile}   (只读，未修改任何配置)")
    print("=" * 78)
    print(f"组合树: {report['inputs']['dump_source']}  ({report['inputs']['dump_lines']} 行, "
          f"sha256 {report['inputs']['dump_sha256'][:12]}…)")
    print(f"条目: 顶层 {report['inventory']['rows_top_level']} / 合计 {report['inventory']['rows_total']}"
          f"  scope: preset {report['inventory']['preset_scopes']} + group {report['inventory']['group_scopes']}")
    print(f"补丁文件: {ctx.args.patch_file}")
    snap = report.get("snapshot", {})
    if snap.get("patch_file", {}).get("exists"):
        print(f"快照: 组合树 sha256 {snap['dump_sha256'][:12]}… / 补丁文件 sha256 "
              f"{snap['patch_file']['sha256'][:12]}… ({snap['patch_file']['mtime']})")
    print("-" * 78)
    shown = [f for f in report["findings"] if f["severity"] in ("CRITICAL", "HIGH", "MEDIUM")]
    rest = [f for f in report["findings"] if f["severity"] not in ("CRITICAL", "HIGH", "MEDIUM")]
    if not ctx.findings:
        print("未发现问题。")
    from collections import Counter as _C
    per_rule = _C(f["rule"] for f in shown)
    printed: Dict[str, int] = {}
    for f in shown:
        printed[f["rule"]] = printed.get(f["rule"], 0) + 1
        if per_rule[f["rule"]] > 3 and printed[f["rule"]] > 2:
            continue  # 同一规则同类项过多时折叠打印（JSON 里完整）
        suffix = ""
        if per_rule[f["rule"]] > 3 and printed[f["rule"]] == 2:
            suffix = f"   （同类共 {per_rule[f['rule']]} 条，其余见 JSON）"
        print(f"  [{f['severity']:<8}] {f['rule']}  {f['title']}{suffix}")
        for ev in f["evidence"][:2]:
            if ev.get("snippet"):
                first = ev["snippet"].splitlines()[0]
                print(f"        {ev['file']}:{ev['line']}  {first[:100]}")
        print(f"        ⇒ {f['recommendation'][:150]}")
    if rest:
        cnt = _C((f["rule"], f["severity"]) for f in rest)
        print("  [低噪声项，详见 JSON] " + ", ".join(f"{r}/{s}×{n}" for (r, s), n in sorted(cnt.items())))
    print("-" * 78)
    print("严重度统计: " + ", ".join(f"{k}={v}" for k, v in counts.items() if v))
    for note in ctx.notes:
        print(f"注: {note}")
    print(f"JSON 报告: {out_path}")
    print(f"退出码: {report['summary']['exit_code']}"
          f"{'（存在 CRITICAL/HIGH）' if report['summary']['exit_code'] else '（无高危）'}")


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def build_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="check-profile-integrity.py",
        description="DSH profile 完整性检查器（只读；检测重复 id / 重复注册 / 失效路径 / service 冲突 / 补丁隐患）",
    )
    p.add_argument("--profile", default="web", help="profile 名（默认 web）")
    p.add_argument("--dsh-home", default=os.environ.get("DSH_HOME", "/home/cx/.dsh-02"),
                   help="DSH_HOME（默认 $DSH_HOME 或 /home/cx/.dsh-02）")
    p.add_argument("--profile-dir", default=None, help="profile 目录（默认 <dsh-home>/profiles/<profile>）")
    p.add_argument("--dsh-install", default="/home/cx/.local/dsh-02", help="DSH 安装目录（含 node_modules/.bin/dsh）")
    p.add_argument("--patch-file", default=None, help="用户层补丁文件（默认 <profile-dir>/cordis.patch.yml）")
    p.add_argument("--patch", action="append", default=[], help="额外 --patch 叠加层（可重复，转发给 dsh）")
    p.add_argument("--dump-file", default=None, help="复用已有的 dump-config 输出，不调用子进程")
    p.add_argument("--base-dump-file", default=None, help="复用已有的 dump-default-config 输出")
    p.add_argument("--no-base", action="store_true", help="不生成基础树（跳过依赖 base 的补丁检查）")
    p.add_argument("--no-import-check", action="store_true", help="跳过 DSH-PI-009 的 import 冒烟测试")
    p.add_argument("--import-timeout", type=int, default=600, help="import 冒烟测试超时秒数（默认 600）")
    p.add_argument("--logs-dir", default=None, help="启动日志目录（默认 <dsh-home>/logs），用于运行时复现取证")
    p.add_argument("--json-out", default="/home/cx/dptest/reports/profile-integrity.json",
                   help="JSON 报告输出路径")
    p.add_argument("--quiet", action="store_true", help="只输出 JSON 路径与退出码")
    args = p.parse_args(argv)
    if args.profile_dir is None:
        args.profile_dir = Path(args.dsh_home) / "profiles" / args.profile
    args.profile_dir = Path(args.profile_dir)
    args.dsh_home = Path(args.dsh_home)
    args.dsh_install = Path(args.dsh_install)
    if args.patch_file is None:
        args.patch_file = args.profile_dir / "cordis.patch.yml"
    args.patch_file = Path(args.patch_file)
    if args.logs_dir is None:
        args.logs_dir = Path(args.dsh_home) / "logs"
    args.logs_dir = Path(args.logs_dir)
    args.patch = [Path(x) for x in args.patch]
    return args


def main(argv: Optional[Sequence[str]] = None) -> int:
    started = _dt.datetime.now().astimezone()
    args = build_args(argv)
    ctx = Context(args)

    try:
        if args.dump_file:
            ctx.dump_text = Path(args.dump_file).read_text(encoding="utf-8")
            ctx.dump_source = str(args.dump_file)
        else:
            ctx.dump_text = dump_config(ctx, args.patch)
            ctx.dump_source = "dsh --profile %s%s --dump-config" % (
                args.profile, " --patch …" if args.patch else "")
        if args.base_dump_file:
            ctx.base_text = Path(args.base_dump_file).read_text(encoding="utf-8")
            ctx.base_source = str(args.base_dump_file)
        elif not args.no_base:
            try:
                ctx.base_text = dump_config(ctx, [], default=True)
                ctx.base_source = "dsh --profile %s --dump-default-config" % args.profile
            except (YamlError, subprocess.SubprocessError) as exc:
                ctx.note(f"基础树 dump 失败，跳过依赖 base 的补丁检查：{exc}")
                ctx.base_text = None

        ctx.rows, ctx.scopes = parse_dump(ctx, ctx.dump_text, ctx.dump_source)

        specifiers = [r.name for r in ctx.rows if r.name and not r.name.startswith(BUILTIN_PREFIX)
                      and local_path_for(ctx, r.name) is None]
        resolution: Dict[str, Dict[str, Any]] = {}
        if specifiers:
            resolution = build_resolution(ctx)

        svc_cache: Dict[str, List[str]] = {}
        ctx.svc_cache = svc_cache
        check_duplicate_ids(ctx)
        check_duplicate_modules(ctx, resolution, svc_cache)
        check_preset_vs_top(ctx, resolution)
        check_paths_and_modules(ctx, resolution)
        check_symlinks(ctx, resolution)
        check_interception_layer(ctx, resolution)
        check_linked_root_deps(ctx, resolution)
        check_import(ctx, resolution)
        check_service_conflicts(ctx, resolution, svc_cache)
        check_preset_isolate(ctx, resolution, svc_cache)
        check_patch_file(ctx, resolution)

        report = build_report(ctx, started)
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not args.quiet:
            print_summary(ctx, report, out_path)
        else:
            print(json.dumps({"json": str(out_path), "exit": report["summary"]["exit_code"],
                              "counts": report["summary"]["counts"]}, ensure_ascii=False))
        return int(report["summary"]["exit_code"])
    except (YamlError, subprocess.SubprocessError, OSError) as exc:
        sys.stderr.write(f"check-profile-integrity: 检查器失败: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
