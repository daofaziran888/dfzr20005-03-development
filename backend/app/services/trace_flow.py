"""更正审批的共用办理步骤：核准生成新号、驳回回退原号。

溯源批次和更正申请两个模块都会触发审批，办理步骤放在这里，
避免两个领域服务互相 import 造成循环依赖。
"""
from __future__ import annotations

from typing import Any

from app.services import links
from app.store import store


def successor_of(correction: dict[str, Any]) -> dict[str, Any] | None:
    successor_id = correction.get("关联更正溯源ID")
    if successor_id in (None, ""):
        return None
    try:
        return store.find("trace_honey", int(successor_id))
    except (TypeError, ValueError):
        return None


def create_successor(correction: dict[str, Any]) -> dict[str, Any]:
    """核准后生成承接更正关系的新溯源编号（草稿态，待旧号作废后确认）。"""
    apiary = correction.get("更正蜂场") or correction.get("更正前蜂场")
    extract = correction.get("更正采收") or correction.get("更正前采收")
    filling = correction.get("更正灌装")
    trace_no = f"TRAC-{apiary}-{extract}-{filling}"
    if any(str(row.get("溯源编号")) == trace_no for row in store.rows("trace_honey")):
        trace_no = f"{trace_no}-C{correction['id']}"

    rows = store.rows("trace_honey")
    successor = {
        "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "溯源编号": trace_no,
        "关联蜂场": apiary,
        "关联采收": extract,
        "关联灌装": filling,
        "溯源类型": "更正",
        "原溯源编号": correction.get("原溯源编号"),
        "更正前蜂场": correction.get("更正前蜂场"),
        "更正前采收": correction.get("更正前采收"),
        "更正状态": "待完成",
        "更正申请ID": correction["id"],
        "登记编号": "",
        "负责人": correction.get("申请人") or "",
        "生效版本": "V1.0",
        "备注说明": f"承接更正申请 {correction['id']}，旧号作废后生效",
    }
    rows.append(successor)
    correction["关联更正溯源ID"] = successor["id"]
    correction["关联更正编号"] = trace_no
    return successor


def mark_trace_correction_pending(original: dict[str, Any], correction: dict[str, Any]) -> None:
    """更正申请提交后，把仍在办理的客诉标成“更正审批中”。

    只追加状态说明，不动受理时编号、照片和原接件凭据。
    """
    for complaint in links.complaint_rows_for_trace(original.get("id")):
        if not links.is_accepted_complaint(complaint):
            continue
        complaint["溯源更正状态"] = "审批中"
        complaint["更正申请ID"] = correction["id"]
        entries = complaint.setdefault("更正关联", [])
        if any(str(item.get("更正申请ID")) == str(correction["id"]) for item in entries):
            continue
        entries.append({
            "更正申请ID": correction["id"],
            "原溯源编号": original.get("溯源编号"),
            "更正后溯源编号": "",
            "更正状态": "审批中",
            "原接件凭据": complaint.get("原接件凭据", ""),
        })


def link_accepted_complaints(correction: dict[str, Any], successor: dict[str, Any]) -> None:
    """把更正后的编号追加到仍在本轮办理的客诉上。

    已受理投诉的受理时编号、照片和原接件凭据保持原样，这里只附加更正关联，
    让受理投诉的人知道旧号作废后可以凭哪条新号继续办理。
    """
    for complaint in links.complaint_rows_for_trace(correction.get("关联溯源")):
        if not links.is_accepted_complaint(complaint):
            continue
        complaint["溯源更正状态"] = "已核准待完成"
        for item in complaint.get("更正关联", []):
            if str(item.get("更正申请ID")) == str(correction["id"]):
                item["更正后溯源编号"] = successor["溯源编号"]
                item["更正后溯源ID"] = successor["id"]
                item["更正状态"] = "已核准待完成"
                break
        else:
            complaint.setdefault("更正关联", []).append({
                "更正申请ID": correction["id"],
                "原溯源编号": correction.get("原溯源编号"),
                "更正后溯源编号": successor["溯源编号"],
                "更正后溯源ID": successor["id"],
                "原接件凭据": complaint.get("原接件凭据", ""),
                "更正状态": "已核准待完成",
            })


def approve_correction(correction: dict[str, Any], note: str = "") -> dict[str, Any]:
    """核准一次更正申请，返回承接新关系的溯源记录。"""
    successor = successor_of(correction) or create_successor(correction)
    correction["status"] = "已核准"
    correction["pending"] = True
    correction["审批结论"] = note or correction.get("审批结论") or "同意更正"
    correction["备注说明"] = "新编号已生成（草稿），待原号撤销后由溯源员确认生效"
    link_accepted_complaints(correction, successor)
    return successor


def mark_complaints_corrected(
    original: dict[str, Any], successor: dict[str, Any] | None
) -> None:
    """更正完成时，给仍在本轮办理的已受理客诉补上更正后责任蜂场。

    受理时编号、照片和原接件凭据不动，只在“更正后责任蜂场”和更正关联上
    记一笔，受理投诉的人据此就能继续办理。
    """
    for complaint in links.complaint_rows_for_trace(original.get("id")):
        if not links.is_accepted_complaint(complaint):
            continue
        complaint["溯源更正状态"] = "已完成"
        for item in complaint.get("更正关联", []):
            if str(item.get("更正申请ID")) == str(original.get("更正申请ID")):
                item["更正状态"] = "已完成"
        if successor is not None:
            complaint["更正后责任蜂场"] = successor.get("关联蜂场")
            complaint["更正后溯源编号"] = successor.get("溯源编号")
            complaint["更正后溯源ID"] = successor.get("id")


def reject_correction(correction: dict[str, Any], note: str = "") -> None:
    correction["status"] = "已撤销"
    correction["pending"] = False
    correction["abnormal"] = True
    correction["审批结论"] = note or "驳回"
    correction["备注说明"] = "申请被驳回，原溯源保持有效"
    trace = links.find_trace(correction.get("关联溯源"))
    if trace is not None and trace.get("status") == "更正审批中":
        trace["status"] = "已确认"
        trace["pending"] = False
        trace["更正状态"] = "已驳回"
    for complaint in links.complaint_rows_for_trace(correction.get("关联溯源")):
        if not links.is_accepted_complaint(complaint):
            continue
        complaint["溯源更正状态"] = "已驳回"
        for item in complaint.get("更正关联", []):
            if str(item.get("更正申请ID")) == str(correction["id"]):
                item["更正状态"] = "已驳回"
