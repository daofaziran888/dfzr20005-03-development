"""客诉查证待办：受理后的补件照片要落到哪个处理入口、由谁接手。

已受理投诉保留受理时的编号、照片和原接件凭据；溯源进入更正审批后，
客户补交的照片仍挂在「原案件（已受理客诉）入口」上，换一张新照片就是一次新查证。
同一份补件（同一案件 + 同一照片）在同一时间只能有一份有效办理。
"""
from __future__ import annotations

from typing import Any

from app.identifiers import (
    ENTRY_ACCEPTED_CASE,
    ENTRY_SUCCESSOR_TRACE,
    ENTRY_TRACE_CORRECTION,
    material_fingerprint,
)
from app.services import links
from app.services.base import BaseModuleService
from app.store import store

ACTIVE_CHECK_STATUSES = ("草稿", "待查证", "查证中")


class ComplaintCheckService(BaseModuleService):
    MODULE = "complaint_check"
    ENTITY = "查证待办"
    OPERATION_TERM = "发起查证"
    LIST_FIELDS = [
        "查证事项", "补件材料", "材料指纹", "关联客诉", "关联溯源",
        "原接件凭据", "客诉关联凭据", "办理入口",
        "责任蜂场", "更正后溯源编号", "承办人", "办理说明",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["查证事项", "补件材料", "关联客诉", "关联溯源"]
    STATUS_ORDER = ["草稿", "待查证", "查证中", "已办结", "已撤回"]
    TERMINAL_STATUSES = ["已办结", "已撤回"]
    ACTION_RULES = {
        "发起查证": "待查证",
        "接手查证": "查证中",
        "完成查证": "已办结",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_ALIASES = {
        "受理查证": "接手查证",
        "办理查证": "接手查证",
        "查证通过": "完成查证",
        "补充查证": "接手查证",
    }
    ACTION_VALUE_FIELDS = {
        "接手查证": ["承办人", "办理入口", "责任蜂场", "办理说明"],
        "完成查证": ["办理说明"],
    }

    # ---------- 入口核定 ----------

    def resolve_entry(
        self, complaint: dict[str, Any], trace: dict[str, Any]
    ) -> dict[str, Any]:
        """核对这份补件照片当前能落到哪个处理入口，并给出责任蜂场。"""
        correction = links.active_correction(trace.get("id"))
        completed = links.completed_correction_for_successor(trace.get("id"))
        accepted_on_old_no = str(complaint.get("受理时溯源编号", "")) == str(
            trace.get("溯源编号", "")
        )

        responsible = trace.get("关联蜂场")
        if completed is not None:
            # 更正已完成：新号就是这一灌装批次的有效身份，责任蜂场归更正后的乙。
            responsible = trace.get("关联蜂场")
            entry = ENTRY_SUCCESSOR_TRACE
            reason = (
                f"更正已完成，新号 {trace.get('溯源编号')} 已是本灌装批次的有效身份，"
                f"补件落到更正后溯源入口"
            )
        elif correction is not None and correction.get("更正类型") == "更正关联蜂场":
            responsible = correction.get("更正蜂场") or trace.get("关联蜂场")
            entry = ENTRY_ACCEPTED_CASE
            if correction.get("status") == "已核准":
                reason = (
                    f"更正已核定（待原号作废），责任蜂场为 {responsible}；"
                    f"补件仍走原案件入口，实际处理人接着办"
                )
            else:
                responsible = ""  # 核定前不生成新的蜂场责任派单
                reason = (
                    "更正尚在审批，原案件已受理：补件照片由「原案件（已受理客诉）入口」接手，"
                    "核定前不生成新的蜂场责任派单"
                )
        elif trace.get("status") == "更正审批中" and accepted_on_old_no:
            # 原案件受理时引用的就是这个旧号：旧号在更正完成前仍可核对，
            # 补件照片落回原案件入口，由原案件的承办人接手。
            responsible = ""
            entry = ENTRY_ACCEPTED_CASE
            reason = "更正审批中，原案件受理时引用的旧号仍可核对；补件照片走原案件入口"
        elif trace.get("status") == "已作废" and accepted_on_old_no:
            completed_here = links.completed_correction_for_original(trace.get("id"))
            successor = links.find_trace(
                (completed_here or completed or {}).get("关联更正溯源ID")
            )
            # 旧号已作废，责任人必须是更正后的乙，不能再看旧号上误录的甲。
            responsible = (successor or {}).get("关联蜂场")
            entry = ENTRY_ACCEPTED_CASE
            reason = (
                f"旧号 {trace.get('溯源编号')} 已作废、旧照片仍可核对；"
                f"后续沿用新号 {(successor or {}).get('溯源编号', '')} 办理"
            )
        elif trace.get("status") == "已确认":
            entry = ENTRY_ACCEPTED_CASE
            reason = "溯源已确认，补件挂在原案件入口"
        else:
            entry = ""
            reason = (
                f"溯源 {trace.get('溯源编号')} 当前为{trace.get('status')}，"
                f"尚未生效，不能承接补件查证"
            )
        return {"办理入口": entry, "责任蜂场": responsible or "", "说明": reason}

    # ---------- 校验 ----------

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        complaint = links.find_complaint(values.get("关联客诉"))
        if complaint is None:
            return False, f"关联客诉 {values.get('关联客诉')} 不存在或已归档"
        if not links.is_accepted_complaint(complaint):
            return False, (
                f"客诉 {complaint['id']} 当前为{complaint.get('status')}，"
                f"只有已受理且未关闭的案件才能补交查证材料"
            )

        trace = links.find_trace(values.get("关联溯源"))
        if trace is None:
            return False, f"关联溯源 {values.get('关联溯源')} 不存在或已归档"

        belongs = str(complaint.get("关联溯源")) == str(trace.get("id"))
        successor_of_case = (
            trace.get("溯源类型") == "更正"
            and str(trace.get("原溯源编号")) == str(complaint.get("受理时溯源编号"))
        )
        old_no_of_case = str(complaint.get("受理时溯源编号")) == str(trace.get("溯源编号"))
        if not (belongs or successor_of_case or old_no_of_case):
            return False, (
                f"溯源 {trace.get('溯源编号')} 与客诉 {complaint['id']} 的受理记录对不上，"
                f"不能挂到这件客诉上"
            )

        accepted_filling = complaint.get("受理时关联灌装")
        if accepted_filling not in (None, "") and str(trace.get("关联灌装")) != str(accepted_filling):
            return False, (
                f"溯源 {trace.get('溯源编号')} 归到灌装 {trace.get('关联灌装')}，"
                f"与原案件受理时的灌装 {accepted_filling} 不一致"
            )

        resolution = self.resolve_entry(complaint, trace)
        if not resolution["办理入口"]:
            return False, resolution["说明"]

        given_entry = str(values.get("办理入口") or "").strip()
        if given_entry:
            if given_entry == ENTRY_TRACE_CORRECTION:
                return False, (
                    f"补件照片不能在「{ENTRY_TRACE_CORRECTION}」发起查证；"
                    f"应走「{resolution['办理入口']}」"
                )
            if given_entry != resolution["办理入口"]:
                return False, (
                    f"这份补件当前应走「{resolution['办理入口']}」，"
                    f"不能走「{given_entry}」；{resolution['说明']}"
                )

        fingerprint = material_fingerprint(complaint["id"], str(values.get("补件材料") or ""))
        duplicate = [
            row for row in store.rows(self.MODULE)
            if str(row.get("关联客诉")) == str(complaint["id"])
            and row.get("材料指纹") == fingerprint
            and row.get("status") in ACTIVE_CHECK_STATUSES
        ]
        if duplicate:
            return False, (
                f"同一份补件已有有效查证待办（ID: {duplicate[0]['id']}），"
                f"更正期间同一份补件只能有一份有效办理"
            )

        conflict = links.confirmed_traces_for_filling(trace.get("关联灌装"))
        if len(conflict) > 1:
            return False, (
                f"灌装批次 {trace.get('关联灌装')} 存在多个有效溯源身份，"
                f"先完成更正再对补件发起查证"
            )
        return True, ""

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is None:
            return entry, missing
        complaint = links.find_complaint(entry.get("关联客诉")) or {}
        trace = links.find_trace(entry.get("关联溯源")) or {}
        resolution = self.resolve_entry(complaint, trace)
        entry["办理入口"] = resolution["办理入口"]
        entry["责任蜂场"] = resolution["责任蜂场"]
        entry["材料指纹"] = material_fingerprint(
            complaint.get("id"), str(entry.get("补件材料") or "")
        )
        entry["原接件凭据"] = complaint.get("原接件凭据", "")
        entry["客诉关联凭据"] = complaint.get("客诉关联凭据", "")
        entry["关联溯源ID"] = trace.get("id")
        entry["关联客诉ID"] = complaint.get("id")
        entry["更正后溯源编号"] = ""
        entry["更正后溯源ID"] = None
        entry["更正状态"] = ""
        entry["办理说明"] = resolution["说明"]
        entry["受理时溯源编号"] = complaint.get("受理时溯源编号", "")
        entry["受理时照片"] = complaint.get("受理时照片", "")
        return entry, []

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        if action == "发起查证":
            if entry.get("status") != "草稿":
                return False, f"查证待办当前为{entry.get('status')}，不能重复发起"
            if not entry.get("办理入口"):
                return False, "查证待办缺少办理入口，无法发起"

        elif action == "接手查证":
            if entry.get("status") not in ("待查证", "查证中"):
                return False, f"查证待办当前为{entry.get('status')}，不能接手"
            complaint = links.find_complaint(entry.get("关联客诉"))
            if complaint is None or not links.is_accepted_complaint(complaint):
                return False, "原案件已关闭，不能接手查证"
            entry_now = str(entry.get("办理入口") or "")
            if entry_now == ENTRY_TRACE_CORRECTION:
                return False, (
                    f"补件照片不能在「{ENTRY_TRACE_CORRECTION}」办理，"
                    f"请回到原案件入口"
                )

        elif action == "完成查证":
            if entry.get("status") != "查证中":
                return False, "只有查证中的待办才能完成"

        return True, ""

    def after_action(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> None:
        if action == "接手查证":
            entry["承办人"] = values.get("承办人") or entry.get("承办人") or entry.get("负责人") or ""
            complaint = links.find_complaint(entry.get("关联客诉")) or {}
            entry["承办人"] = entry["承办人"] or complaint.get("负责人", "")
            entry["办理说明"] = values.get("办理说明") or entry.get("办理说明") or "已接手补件查证"
        elif action == "完成查证":
            entry["办理说明"] = values.get("办理说明") or entry.get("办理说明") or "查证完成"
            entry["查证结论"] = values.get("查证结论") or entry.get("查证结论") or "已完成"

    # ---------- 核对 ----------

    @staticmethod
    def _cross_check_text(trace: dict[str, Any]) -> str:
        from app.services.trace_honey import TraceHoneyService

        return TraceHoneyService().cross_check(trace)

    def audit_by_trace_no(self, trace_no: str) -> dict[str, Any]:
        """用（旧/新）溯源编号核对原照片、回执及补件查证。"""
        trace = links.find_trace_by_number(trace_no)
        if trace is None:
            return {"溯源编号": trace_no, "存在": False}
        complaints = list(links.complaint_rows_for_trace(trace["id"]))
        checks = [
            row for row in store.rows(self.MODULE)
            if str(row.get("关联溯源")) == str(trace["id"])
            or str(row.get("关联溯源ID")) == str(trace["id"])
            or str(row.get("更正后溯源编号")) == str(trace_no)
            or str(row.get("受理时溯源编号")) == str(trace_no)
        ]
        return {
            "溯源编号": trace_no,
            "存在": True,
            "关系核对": self._cross_check_text(trace),
            "status": trace.get("status"),
            "溯源类型": trace.get("溯源类型"),
            "关联蜂场": trace.get("关联蜂场"),
            "关联采收": trace.get("关联采收"),
            "关联灌装": trace.get("关联灌装"),
            "原溯源编号": trace.get("原溯源编号"),
            "更正状态": trace.get("更正状态"),
            "客诉": [
                {
                    "id": item.get("id"),
                    "status": item.get("status"),
                    "受理时溯源编号": item.get("受理时溯源编号"),
                    "受理时照片": item.get("受理时照片"),
                    "原接件凭据": item.get("原接件凭据"),
                    "客诉关联凭据": item.get("客诉关联凭据"),
                    "受理时责任蜂场": item.get("受理时责任蜂场"),
                    "更正后责任蜂场": item.get("更正后责任蜂场"),
                    "更正关联": item.get("更正关联", []),
                }
                for item in complaints
            ],
            "查证待办": checks,
        }
