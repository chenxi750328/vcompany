#!/usr/bin/env python3
"""四方会 @提及 / 【致】解析 — 指定需回答者。"""
from __future__ import annotations

import re
from typing import Callable

# memberId -> (@别名, …) 小写匹配
_DEFAULT_ALIASES: dict[str, tuple[str, ...]] = {
    "ag-chenfangsi": ("陈方思", "思", "chenfangsi", "ag-chenfangsi"),
    "ag-chenfangzhu": ("陈方柱", "柱", "chenfangzhu", "ag-chenfangzhu"),
    "ag-chenfangxian": ("陈方弦", "弦", "chenfangxian", "ag-chenfangxian"),
    "ag-chenfangduan": ("陈方端", "端", "chenfangduan", "ag-chenfangduan"),
}

_MENTION_RE = re.compile(r"@([^\s@，。；;！!？?、]+)")
_ZHIZHI_RE = re.compile(r"【致[:：]\s*([^】]+)】")


def mention_aliases_for(
    member_ids: list[str],
    *,
    label_for: Callable[[str], str] | None = None,
) -> dict[str, str]:
    """别名（小写）→ memberId。"""
    out: dict[str, str] = {}
    for mid in member_ids:
        mid = str(mid or "").strip()
        if not mid:
            continue
        names = list(_DEFAULT_ALIASES.get(mid, ()))
        if label_for:
            label = label_for(mid)
            if label:
                names.append(label)
        names.append(mid)
        names.append(mid.removeprefix("ag-"))
        for name in names:
            key = name.strip().lower()
            if key:
                out[key] = mid
    return out


def _resolve_alias(token: str, alias_map: dict[str, str]) -> str | None:
    key = (token or "").strip().lower()
    if not key:
        return None
    if key in alias_map:
        return alias_map[key]
    if key.startswith("ag-") and key in alias_map:
        return alias_map[key]
    return None


def extract_respondent_ids(text: str, alias_map: dict[str, str]) -> list[str]:
    """从正文提取 @ / 【致】指定的 memberId（有序去重）。"""
    found: list[str] = []
    seen: set[str] = set()

    for m in _MENTION_RE.finditer(text or ""):
        mid = _resolve_alias(m.group(1), alias_map)
        if mid and mid not in seen:
            seen.add(mid)
            found.append(mid)

    for m in _ZHIZHI_RE.finditer(text or ""):
        chunk = m.group(1)
        for part in re.split(r"[、,，/\s]+", chunk):
            mid = _resolve_alias(part, alias_map)
            if mid and mid not in seen:
                seen.add(mid)
                found.append(mid)

    return found


def strip_mention_tokens(text: str) -> str:
    """展示用：去掉 @token 与 【致：…】。"""
    s = _ZHIZHI_RE.sub("", text or "")
    s = _MENTION_RE.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def _global_alias_map() -> dict[str, str]:
    out: dict[str, str] = {}
    for mid, names in _DEFAULT_ALIASES.items():
        for name in (*names, mid, mid.removeprefix("ag-")):
            key = name.strip().lower()
            if key:
                out[key] = mid
    return out


def resolve_respondents(
    text: str,
    attendees: list[str],
    *,
    label_for: Callable[[str], str] | None = None,
    explicit: list[str] | None = None,
) -> tuple[str, list[str], list[str]]:
    """
    与在席名单求交，返回 (展示正文, respondent_ids, labels)。
    无 @/【致】时 respondents = 全部 attendees。
    """
    attendees = [str(a).strip() for a in attendees if str(a or "").strip()]
    if not attendees:
        raise ValueError("no_attendees")

    alias_map = {**_global_alias_map(), **mention_aliases_for(attendees, label_for=label_for)}
    parsed = extract_respondent_ids(text, alias_map)
    if explicit:
        parsed = [str(x).strip() for x in explicit if str(x or "").strip()]

    if not parsed:
        if _MENTION_RE.search(text) or _ZHIZHI_RE.search(text):
            raise ValueError("respondent_not_seated:unresolved")
        targets = list(attendees)
    else:
        att_set = set(attendees)
        targets = [mid for mid in parsed if mid in att_set]
        missing = [mid for mid in parsed if mid not in att_set]
        if missing:
            raise ValueError(f"respondent_not_seated:{','.join(missing)}")

    display = strip_mention_tokens(text) if parsed else text.strip()
    if not display:
        display = text.strip()

    labels = [label_for(mid) if label_for else mid for mid in targets]
    return display, targets, labels


def format_meeting_header(
    *,
    display_text: str,
    attendee_labels: list[str],
    respondent_labels: list[str],
    wo_id: str,
) -> str:
    """生成 turn prompt 头。"""
    if not respondent_labels or set(respondent_labels) >= set(attendee_labels):
        target = "、".join(respondent_labels or attendee_labels)
        head = f"【多方会·总裁→{target}（需回答）】"
    else:
        resp = "、".join(f"{lb}（需回答）" for lb in respondent_labels)
        audience = [lb for lb in attendee_labels if lb not in respondent_labels]
        aud = "、".join(f"{lb}（旁听）" for lb in audience) if audience else ""
        sep = "｜" if aud else ""
        head = f"【多方会·总裁→{resp}{sep}{aud}】"
    return (
        f"{head}{display_text}\n\n"
        f"请在本线程语境下直接回答总裁；可执行命令、互相对质。工单：{wo_id}"
    )
