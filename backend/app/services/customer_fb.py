"""客诉反馈领域服务：客诉记录关联溯源批次，实现问题追踪闭环。

已受理的客诉在受理时留下快照：受理时引用的溯源编号、照片和原接件凭据。
之后溯源发生更正，原快照不变；客服凭客诉关联凭据继续受理、转办和恢复查证。
"""
from __future__ import annotations

from typing import Any

from app.identifiers import (
    ACCEPTED_COMPLAINT_STATUSES,
    make_credential,
    make_receipt,
)
from app.services import links
from app.services.base import BaseModuleService
from app.store import store


def expected_credential(complaint: dict[str, Any]) -> str:
    receipt = str(complaint.get("原接件凭据") or "")
    if not receipt:
        return ""
    return make_credential(complaint.get("id"), receipt)


class CustomerFbService(BaseModuleService):
    MODULE = "customer_fb"
    ENTITY = "客诉记录"
    OPERATION_TERM = "关闭客诉"
    LIST_FIELDS = [
        "客诉内容", "涉及批次", "处理进展", "答复结果", "关联溯源",
        "受理时溯源编号", "受理时照片", "原接件凭据", "客诉关联凭据",
        "受理时责任蜂场", "更正后责任蜂场",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["客诉内容", "涉及批次", "处理进展", "关联溯源"]
    STATUS_ORDER = ["草稿", "待确认", "已受理", "查证中", "已转办", "已确认", "已撤回"]
    TERMINAL_STATUSES = ["已确认", "已撤回"]
    ACTION_RULES = {
        "关闭客诉": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "受理客诉": "已受理",
        "转办查证": "已转办",
        "恢复查证": "查证中",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_ALIASES = {
        "受理投诉": "受理客诉",
        "转办投诉": "转办查证",
        "恢复查证办理": "恢复查证",
    }
    ACTION_VALUE_FIELDS = {
        "受理客诉": ["受理照片", "原接件凭据", "受理人", "负责人"],
        "转办查证": ["客诉关联凭据", "转办对象", "办理说明"],
        "恢复查证": ["客诉关联凭据", "办理说明"],
    }

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        trace_id = values.get("关联溯源")
        if trace_id is not None:
            try:
                tid = int(trace_id)
            except (ValueError, TypeError):
                return False, f"关联溯源 ID 无效：{trace_id}"
            trace = links.find_trace(tid)
            if trace is None or trace.get("status") == "已撤回":
                return False, f"关联溯源记录 {tid} 不存在或已被撤回"
            if trace.get("status") in ("已作废", "草稿", "待确认", "更正审批中"):
                no = trace.get("溯源编号")
                return False, (
                    f"溯源 {no} 当前为{trace.get('status')}，不能作为新客诉的登记对象；"
                    f"新客诉请用更正后已生效的溯源编号"
                )
        return True, ""

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        if action == "关闭客诉":
            tid = entry.get("关联溯源")
            if tid is not None:
                try:
                    tid = int(tid)
                except (ValueError, TypeError):
                    return False, f"关联溯源 ID 无效：{tid}"
                trace = store.find("trace_honey", tid)
                if trace is None or trace.get("status") == "已撤回":
                    return False, f"关联溯源记录 {tid} 不存在或已被撤回"
                if trace.get("status") == "已作废":
                    # 旧号作废但原案件已办完更正/撤销，凭原接件凭据仍可结案。
                    if entry.get("溯源更正状态") != "已完成":
                        return False, (
                            f"溯源 {trace.get('溯源编号')} 已作废且更正尚未完成，"
                            f"请先办完更正再关闭客诉"
                        )
                elif trace.get("status") != "已确认":
                    return False, (
                        f"关联溯源记录 {tid} 当前为{trace.get('status')}，"
                        f"请先确认溯源记录后再关闭客诉"
                    )

        elif action == "受理客诉":
            if entry.get("status") not in ("草稿", "待确认"):
                return False, f"客诉记录当前为{entry.get('status')}，不能重复受理"
            if entry.get("客诉关联凭据"):
                return False, "客诉已经签发过关联凭据，请勿重复受理"
            trace = links.find_trace(entry.get("关联溯源"))
            if trace is None:
                return False, f"关联溯源 {entry.get('关联溯源')} 不存在或已归档"
            if trace.get("status") != "已确认":
                return False, (
                    f"溯源 {trace.get('溯源编号')} 当前为{trace.get('status')}，"
                    f"不能作为受理时引用的有效溯源身份"
                )
            conflict = links.confirmed_traces_for_filling(trace.get("关联灌装"))
            if len(conflict) > 1:
                return False, f"灌装批次 {trace.get('关联灌装')} 存在多个有效溯源身份，无法受理"

        elif action in ("转办查证", "恢复查证"):
            if not links.is_accepted_complaint(entry):
                return False, (
                    f"客诉记录当前为{entry.get('status')}，只有已受理且未关闭的客诉才能转办或恢复查证"
                )
            credential = expected_credential(entry)
            if not credential:
                return False, "客诉缺少客诉关联凭据，请先受理客诉"

        return True, ""

    def validate_action_values(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> tuple[bool, str]:
        if action in ("转办查证", "恢复查证"):
            given = str(values.get("客诉关联凭据") or "").strip()
            expected = expected_credential(entry)
            if given and expected and given != expected:
                return False, f"客诉关联凭据与案件不符：{given}"
        return True, ""

    def after_action(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> None:
        if action == "受理客诉":
            self._accept(entry, values)
        elif action == "转办查证":
            self._record_link(entry, "已转办", values.get("办理说明") or "转办查证")
        elif action == "恢复查证":
            self._record_link(entry, "查证中", values.get("办理说明") or "恢复查证")

    def _accept(self, entry: dict[str, Any], values: dict[str, Any]) -> None:
        trace = links.find_trace(entry.get("关联溯源")) or {}
        trace_no = str(trace.get("溯源编号", ""))
        receipt = str(values.get("原接件凭据") or "").strip()
        if not receipt:
            receipt = make_receipt(entry["id"], trace_no)
        entry["受理时溯源编号"] = trace_no
        entry["受理时照片"] = values.get("受理照片") or entry.get("受理时照片") or ""
        entry["原接件凭据"] = receipt
        entry["客诉关联凭据"] = make_credential(entry["id"], receipt)
        entry["受理时责任蜂场"] = trace.get("关联蜂场")
        entry["更正后责任蜂场"] = ""
        entry["受理时关联溯源ID"] = trace.get("id")
        entry["受理时关联灌装"] = trace.get("关联灌装")
        self._record_link(
            entry, "已受理", f"受理时引用 {trace_no}，原接件凭据 {receipt}"
        )

    def _record_link(self, entry: dict[str, Any], status: str, detail: str) -> None:
        trace = links.find_trace(entry.get("关联溯源"))
        links.record_complaint_link(entry, trace=trace, status=status, detail=detail)

    def audit(self, complaint_id: int) -> dict[str, Any]:
        """返回一件客诉的受理快照、凭据和更正关联，用于核对照片/回执。"""
        complaint = store.find("customer_fb", complaint_id)
        if complaint is None:
            return {}
        return {
            "id": complaint["id"],
            "status": complaint.get("status"),
            "受理时溯源编号": complaint.get("受理时溯源编号"),
            "受理时照片": complaint.get("受理时照片"),
            "原接件凭据": complaint.get("原接件凭据"),
            "客诉关联凭据": complaint.get("客诉关联凭据"),
            "受理时责任蜂场": complaint.get("受理时责任蜂场"),
            "更正后责任蜂场": complaint.get("更正后责任蜂场"),
            "关联溯源": complaint.get("关联溯源"),
            "更正关联": complaint.get("更正关联", []),
            "客诉关联履历": complaint.get("客诉关联履历", []),
        }


# 供其他服务判定的常量再次导出，避免重复字符串。
ACCEPTED = ACCEPTED_COMPLAINT_STATUSES
