"""溯源更正申请：记录更正前后的蜂场、采收关系和审批结论。

申请由溯源员在「溯源批次」里发起，本模块负责审批办理：
核准后生成承接更正关系的新溯源编号，旧编号不删除、不换号。
"""
from __future__ import annotations

from typing import Any

from app.services import links, trace_flow
from app.services.base import BaseModuleService
from app.store import store


class TraceCorrectionService(BaseModuleService):
    MODULE = "trace_correction"
    ENTITY = "更正申请"
    OPERATION_TERM = "核准更正"
    LIST_FIELDS = [
        "关联溯源", "更正类型", "原溯源编号", "更正前蜂场", "更正前采收",
        "更正蜂场", "更正采收", "更正灌装", "关联更正编号",
        "审批结论", "申请人", "更正理由",
    ]
    REQUIRED_FIELDS = ["更正类型", "关联溯源", "原溯源编号"]
    STATUS_ORDER = ["待审批", "已核准", "已完成", "已撤销"]
    TERMINAL_STATUSES = ["已完成", "已撤销"]
    ACTION_RULES = {
        "核准更正": "已核准",
        "驳回更正": "已撤销",
    }
    NEGATIVE_ACTIONS = ["驳回更正"]

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        trace = links.find_trace(values.get("关联溯源"))
        if trace is None:
            return False, f"关联溯源 {values.get('关联溯源')} 不存在或已归档"
        return True, ""

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        trace = links.find_trace(entry.get("关联溯源"))
        if trace is None:
            return False, f"关联溯源 {entry.get('关联溯源')} 不存在或已归档"

        if entry.get("status") != "待审批":
            return False, f"更正申请当前为{entry.get('status')}，不能重复办理"

        if action == "核准更正":
            if trace.get("status") != "更正审批中":
                return False, (
                    f"原溯源 {entry.get('原溯源编号')} 当前为{trace.get('status')}，"
                    f"不在更正审批中"
                )
            if not entry.get("更正蜂场") or not entry.get("更正采收"):
                return False, "更正申请缺少更正后的蜂场或采收，不能核准"
            try:
                aid = int(entry["更正蜂场"])
                eid = int(entry["更正采收"])
            except (ValueError, TypeError):
                return False, "更正后的蜂场/采收 ID 无效"
            if not store.exists_confirmed("apiary_site", aid):
                return False, f"更正蜂场 {aid} 未确认，不能核准"
            extract = store.find("honey_extract", eid)
            if extract is None or extract.get("status") != "已确认":
                return False, f"更正采收批次 {eid} 未确认，不能核准"
            if str(extract.get("关联蜂场")) != str(aid):
                return False, f"更正采收批次 {eid} 不属于蜂场 {aid}，蜂场与采收关系对不上"
            if str(entry.get("更正灌装")) != str(trace.get("关联灌装")):
                return False, "更正前后灌装批次不一致，不能核准"

        return True, ""

    def after_action(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> None:
        if action == "核准更正":
            trace_flow.approve_correction(entry, values.get("审批结论") or "")
        elif action == "驳回更正":
            trace_flow.reject_correction(entry, values.get("审批结论") or "")
