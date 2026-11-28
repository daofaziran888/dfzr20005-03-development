"""跨模块关联查询：按旧溯源编号反查、按灌装批次核对溯源身份。

只读查询和格式化，状态流转仍留在各模块服务里，避免服务之间互相 import。
"""
from __future__ import annotations

from typing import Any, Iterable

from app.identifiers import ACCEPTED_COMPLAINT_STATUSES
from app.store import store


def find_trace(trace_id: Any) -> dict[str, Any] | None:
    try:
        return store.find("trace_honey", int(trace_id))
    except (TypeError, ValueError):
        return None


def find_trace_by_number(trace_no: str) -> dict[str, Any] | None:
    for row in store.rows("trace_honey"):
        if str(row.get("溯源编号", "")) == str(trace_no):
            return row
    return None


def find_complaint(complaint_id: Any) -> dict[str, Any] | None:
    try:
        return store.find("customer_fb", int(complaint_id))
    except (TypeError, ValueError):
        return None


def is_accepted_complaint(row: dict[str, Any]) -> bool:
    return row.get("status") in ACCEPTED_COMPLAINT_STATUSES


def complaint_rows_for_trace(trace_id: Any) -> Iterable[dict[str, Any]]:
    """按溯源ID或受理时引用的溯源编号找客诉。

    更正完成后，客诉的“关联溯源”已经跟着新号/旧号分别处理，
    所以两个口径都要认，否则旧号作废后就查不到原案件了。
    """
    target = find_trace(trace_id)
    no = str(target.get("溯源编号")) if target else ""
    for row in store.rows("customer_fb"):
        if str(row.get("关联溯源", "")) == str(trace_id):
            yield row
            continue
        if no and str(row.get("受理时溯源编号", "")) == no:
            yield row


def open_check_rows(trace_id: Any) -> list[dict[str, Any]]:
    """该溯源身份下仍可继续办理的查证待办。"""
    target = find_trace(trace_id)
    no = str(target.get("溯源编号")) if target else ""
    return [
        row for row in store.rows("complaint_check")
        if (
            str(row.get("关联溯源", "")) == str(trace_id)
            or str(row.get("关联溯源ID", "")) == str(trace_id)
            or (no and str(row.get("受理时溯源编号", "")) == no)
        )
        and row.get("status") in ("草稿", "待查证", "查证中")
    ]


def confirmed_traces_for_filling(filling_id: Any) -> list[dict[str, Any]]:
    """一个灌装批次在某个处理时点有效（已确认）的溯源身份。"""
    return [
        row for row in store.rows("trace_honey")
        if str(row.get("关联灌装", "")) == str(filling_id)
        and row.get("status") == "已确认"
    ]


def active_correction(trace_id: Any, correction_type: str | None = None) -> dict[str, Any] | None:
    """返回仍在本轮审批中（含已核准待完成）的更正申请。

    更正申请本身用「待审批/已核准」，不能用旧版「审批中」，
    否则状态对不上会把已核准的申请当成待审批。
    """
    found: list[dict[str, Any]] = []
    for row in store.rows("trace_correction"):
        if str(row.get("关联溯源", "")) != str(trace_id):
            continue
        if row.get("status") not in ("待审批", "已核准"):
            continue
        if correction_type and row.get("更正类型") != correction_type:
            continue
        found.append(row)
    return found[-1] if found else None


def completed_correction_for_successor(trace_id: Any) -> dict[str, Any] | None:
    """按更正后的溯源记录反查已完成的更正申请。"""
    for row in store.rows("trace_correction"):
        if row.get("status") != "已完成":
            continue
        if str(row.get("关联更正溯源ID", "")) == str(trace_id):
            return row
    return None


def completed_correction_for_original(trace_id: Any) -> dict[str, Any] | None:
    """按旧溯源记录反查已完成的更正申请（旧号作废后仍可按原案件核对）。"""
    for row in store.rows("trace_correction"):
        if row.get("status") != "已完成":
            continue
        if str(row.get("关联溯源", "")) == str(trace_id):
            return row
    return None


def record_complaint_link(
    complaint: dict[str, Any],
    *,
    trace: dict[str, Any] | None,
    status: str,
    detail: str,
) -> dict[str, Any]:
    """把一次受理/转办/恢复查证的办理痕迹追加到客诉记录上。"""
    trace_no = str((trace or {}).get("溯源编号", complaint.get("受理时溯源编号", "")))
    link = {
        "状态": status,
        "关联溯源": trace_no,
        "关联溯源ID": (trace or {}).get("id", complaint.get("关联溯源")),
        "说明": detail,
    }
    complaint.setdefault("客诉关联履历", []).append(link)
    return link
