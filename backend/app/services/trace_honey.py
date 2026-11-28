"""溯源批次领域服务：关联蜂场、采收、灌装形成完整溯源链，自动生成溯源编号。

溯源批次发出去以后发现处理批次填错，不能直接改号：溯源员对已确认的溯源
发起「申请撤销溯源」，由更正申请核定新关系。旧编号不删除、不换号，继续供
已受理客诉核对照片和回执；新编号承接更正后的蜂场/采收关系。

同一灌装批次在同一处理时点最多只有一个对新客诉有效的溯源身份（已确认）。
"""
from __future__ import annotations

from typing import Any

from app.services import links, trace_flow
from app.services.base import BaseModuleService
from app.store import store


class TraceHoneyService(BaseModuleService):
    MODULE = "trace_honey"
    ENTITY = "溯源记录"
    OPERATION_TERM = "生成溯源"
    LIST_FIELDS = [
        "溯源编号", "关联蜂场", "关联采收", "关联灌装", "溯源类型",
        "原溯源编号", "更正前蜂场", "更正前采收", "更正状态",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联蜂场", "关联采收", "关联灌装"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "更正审批中", "已撤回", "已作废"]
    TERMINAL_STATUSES = ["已确认", "已撤回", "已作废"]
    ACTION_RULES = {
        "生成溯源": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
        "申请撤销溯源": "更正审批中",
        "撤回更正申请": "已确认",
        "撤销溯源": "已撤回",
        "完成溯源更正": "已作废",
    }
    NEGATIVE_ACTIONS = ["撤回记录", "撤销溯源", "完成溯源更正"]
    ACTION_ALIASES = {"提交审批": "申请撤销溯源"}

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """覆写以自动生成溯源编号。"""
        values = dict(values)
        if not values.get("溯源编号"):
            # 生成溯源编号：TRAC-{蜂场ID}-{采收ID}-{灌装ID}
            apiary = values.get("关联蜂场", "00")
            extract = values.get("关联采收", "00")
            filling = values.get("关联灌装", "00")
            values["溯源编号"] = f"TRAC-{apiary}-{extract}-{filling}"
        entry, missing = super().create_entry(values)
        if entry is not None:
            entry["溯源类型"] = "原始"
            entry["原溯源编号"] = ""
            entry["更正前蜂场"] = ""
            entry["更正前采收"] = ""
            entry["更正状态"] = ""
            entry["更正申请ID"] = None
        return entry, missing

    # ---------- 校验 ----------

    def _parse_ids(
        self, values: dict[str, Any], *, check_exists: bool
    ) -> tuple[tuple[int, int, int] | None, str]:
        apiary = values.get("关联蜂场")
        extract = values.get("关联采收")
        fill = values.get("关联灌装")
        try:
            aid, eid, fid = int(apiary), int(extract), int(fill)
        except (ValueError, TypeError):
            return None, f"关联蜂场/采收/灌装的 ID 无效：{apiary}/{extract}/{fill}"

        if check_exists:
            if not store.exists("apiary_site", aid):
                return None, f"关联蜂场 {aid} 不存在或已被撤回"
            if not store.exists("honey_extract", eid):
                return None, f"关联采收批次 {eid} 不存在或已被撤回"
            if not store.exists("filling_line", fid):
                return None, f"关联灌装批次 {fid} 不存在或已被撤回"
        else:
            if not store.exists_confirmed("apiary_site", aid):
                return None, f"关联蜂场 {aid} 未确认，请先确认蜂场后再生成溯源"
            if not store.exists_confirmed("honey_extract", eid):
                return None, f"关联采收批次 {eid} 未确认，请先确认采收批次"
            if not store.exists_confirmed("filling_line", fid):
                return None, f"关联灌装批次 {fid} 未确认，请先确认灌装批次"
        return (aid, eid, fid), ""

    def _valid_identity_conflict(
        self, trace_id: Any, filling_id: Any, exclude: tuple[Any, ...] = ()
    ) -> str:
        """一个灌装批次在同一处理时点最多一个对客诉有效的溯源身份。"""
        try:
            fid = int(filling_id)
        except (ValueError, TypeError):
            return f"关联灌装批次 ID 无效：{filling_id}"
        skipped = {int(trace_id), *(int(item) for item in exclude)}
        others = [
            row for row in links.confirmed_traces_for_filling(fid)
            if int(row.get("id", 0)) not in skipped
        ]
        if not others:
            return ""
        numbers = "、".join(str(row.get("溯源编号")) for row in others)
        return (
            f"灌装批次 {fid} 已有对新客诉有效的溯源身份 {numbers}，"
            f"同一处理时点只能保留一个；请先撤回或更正原溯源"
        )

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        _, msg = self._parse_ids(values, check_exists=True)
        if msg:
            return False, msg
        return True, ""

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        if action == "生成溯源":
            _, msg = self._parse_ids(entry, check_exists=False)
            if msg:
                return False, msg
            conflict = self._valid_identity_conflict(entry["id"], entry.get("关联灌装"))
            if conflict:
                return False, conflict
            if entry.get("溯源类型") == "更正" and entry.get("原溯源编号"):
                original = links.find_trace_by_number(str(entry["原溯源编号"]))
                if original is not None and original.get("status") not in ("已撤回", "已作废"):
                    return False, "原溯源编号尚未撤销/作废，更正后的溯源不能先生效"

        elif action == "申请撤销溯源":
            if entry.get("status") != "已确认":
                return False, (
                    f"溯源记录 {entry['id']} 当前为{entry.get('status')}，"
                    f"只有已确认的溯源才能申请撤销或更正"
                )
            existing = links.active_correction(entry["id"])
            if existing is not None:
                return False, (
                    f"溯源记录 {entry['id']} 已有更正申请（ID: {existing['id']}，"
                    f"状态：{existing.get('status')}），请先办结后再提交新的申请"
                )

        elif action == "撤回更正申请":
            correction = links.active_correction(entry["id"])
            if entry.get("status") != "更正审批中" or correction is None:
                return False, "当前没有可撤回的更正申请"
            if correction.get("status") != "待审批":
                return False, "更正申请已经核准，不能再撤回，请走完成更正或撤销溯源"

        elif action == "撤销溯源":
            correction = links.active_correction(entry["id"])
            if entry.get("status") != "更正审批中":
                return False, "只有更正审批中的溯源记录才能撤销"
            if correction is None or correction.get("status") != "已核准":
                return False, "撤销申请尚未核准，不能撤销原溯源"
            if correction.get("更正类型") != "撤销溯源":
                return False, "本次申请是更正关联关系，请走「完成溯源更正」"

        elif action == "完成溯源更正":
            correction = links.active_correction(entry["id"])
            if entry.get("status") != "更正审批中":
                return False, "只有更正审批中的溯源记录才能完成更正"
            if correction is None or correction.get("status") != "已核准":
                return False, "更正申请尚未核准，不能生成更正后的溯源"
            if correction.get("更正类型") == "撤销溯源":
                return False, "本次申请是撤销溯源，请走「撤销溯源」"
            successor = trace_flow.successor_of(correction)
            if successor is None:
                return False, "更正后的溯源记录尚未生成"
            if successor.get("status") not in ("草稿", "待确认"):
                return False, "更正后的溯源已经生效，请直接核对新编号"
            if str(successor.get("关联灌装")) != str(entry.get("关联灌装")):
                return False, (
                    f"更正前后灌装批次不一致（原 {entry.get('关联灌装')}，"
                    f"新 {successor.get('关联灌装')}），不能完成更正"
                )
            # 完成更正的同一步里旧号会作废，所以核对冲突时要排除旧号和新号本身。
            conflict = self._valid_identity_conflict(
                successor["id"], successor.get("关联灌装"), exclude=(entry["id"],)
            )
            if conflict:
                return False, conflict

        return True, ""

    def validate_action_values(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> tuple[bool, str]:
        if action != "申请撤销溯源":
            return True, ""

        correction_type = str(values.get("更正类型") or "").strip()
        if correction_type not in ("更正关联蜂场", "更正关联采收", "撤销溯源"):
            return False, "请填写更正类型：更正关联蜂场 / 更正关联采收 / 撤销溯源"
        if not str(values.get("更正理由") or "").strip():
            return False, "请填写更正理由，便于受理投诉的人核对"

        if correction_type == "撤销溯源":
            return True, ""

        original_apiary = int(entry.get("关联蜂场") or 0)
        original_extract = int(entry.get("关联采收") or 0)
        apiary = values.get("更正蜂场")
        extract = values.get("更正采收")

        if correction_type == "更正关联蜂场":
            if apiary in (None, ""):
                return False, "更正关联蜂场必须填写更正后的蜂场"
            try:
                aid = int(apiary)
            except (ValueError, TypeError):
                return False, f"更正蜂场 ID 无效：{apiary}"
            if not store.exists_confirmed("apiary_site", aid):
                return False, f"更正蜂场 {aid} 未确认，不能作为更正后的责任蜂场"
            if aid == original_apiary:
                return False, f"更正蜂场 {aid} 与原溯源指向的蜂场相同，无需更正"
        else:
            # 只换采收：蜂场保持不变，仍需核定采收是否属于该蜂场
            aid = original_apiary

        if extract in (None, ""):
            return False, "请填写本次更正核定的采收批次"
        try:
            eid = int(extract)
        except (ValueError, TypeError):
            return False, f"更正采收 ID 无效：{extract}"
        extract_row = store.find("honey_extract", eid)
        if extract_row is None or extract_row.get("status") == "已撤回":
            return False, f"更正采收批次 {eid} 不存在或已被撤回"
        if str(extract_row.get("关联蜂场")) != str(aid):
            return False, (
                f"更正采收批次 {eid} 不属于更正后的蜂场 {aid}，"
                f"蜂场与采收关系对不上"
            )
        if correction_type == "更正关联采收" and eid == original_extract:
            return False, f"更正采收批次 {eid} 与原溯源的采收相同，无需更正"

        filling = values.get("更正灌装")
        if filling not in (None, "") and str(filling) != str(entry.get("关联灌装")):
            return False, "更正前后灌装批次必须一致，不能借更正更换灌装批次"

        return True, ""

    # ---------- 动作副作用 ----------

    def after_action(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> None:
        if action == "申请撤销溯源":
            self._open_correction(entry, values)
        elif action == "撤回更正申请":
            self._close_correction(entry)
        elif action == "撤销溯源":
            self._finalize_revocation(entry)
        elif action == "完成溯源更正":
            self._finalize_correction(entry, values)

    def _open_correction(self, entry: dict[str, Any], values: dict[str, Any]) -> None:
        rows = store.rows("trace_correction")
        correction = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": "待审批",
            "pending": True,
            "abnormal": False,
            "更正类型": values.get("更正类型"),
            "关联溯源": entry["id"],
            "原溯源编号": entry.get("溯源编号"),
            "更正前蜂场": entry.get("关联蜂场"),
            "更正前采收": entry.get("关联采收"),
            "更正蜂场": values.get("更正蜂场") or entry.get("关联蜂场"),
            "更正采收": values.get("更正采收") or entry.get("关联采收"),
            "更正灌装": entry.get("关联灌装"),
            "更正理由": values.get("更正理由") or "",
            "申请人": values.get("申请人") or entry.get("负责人") or "",
            "审批结论": "",
            "关联更正溯源ID": None,
            "关联更正编号": "",
            "原接件凭据": "",
            "客诉关联凭据": "",
            "备注说明": "更正完成前旧编号保持可核对，已受理客诉继续用原接件凭据办理",
        }
        rows.append(correction)
        entry["更正状态"] = "待审批"
        entry["更正申请ID"] = correction["id"]
        trace_flow.mark_trace_correction_pending(entry, correction)

    def _close_correction(self, entry: dict[str, Any]) -> None:
        correction = links.active_correction(entry["id"])
        if correction is None:
            return
        correction["status"] = "已撤销"
        correction["pending"] = False
        correction["审批结论"] = "申请人撤回"
        entry["更正状态"] = "已撤回"
        entry["更正申请ID"] = correction["id"]
        for complaint in links.complaint_rows_for_trace(entry["id"]):
            if links.is_accepted_complaint(complaint):
                complaint["溯源更正状态"] = "已撤回"

    def _finalize_revocation(self, entry: dict[str, Any]) -> None:
        correction = links.active_correction(entry["id"])
        if correction is None:
            return
        correction["status"] = "已完成"
        correction["pending"] = False
        correction["审批结论"] = correction.get("审批结论") or "同意撤销"
        correction["完成说明"] = "原溯源编号保留可查，不再对新客诉生效"
        entry["更正状态"] = "已完成（撤销）"
        self._rehome_check_todos(entry, successor=None)

    def _finalize_correction(self, entry: dict[str, Any], values: dict[str, Any]) -> None:
        correction = links.active_correction(entry["id"])
        if correction is None:
            return
        successor = trace_flow.successor_of(correction)
        if successor is not None:
            successor["status"] = "已确认"
            successor["pending"] = False
            successor["更正状态"] = "已完成"
            for field in ("登记编号", "负责人", "生效版本", "备注说明"):
                if values.get(field) not in (None, ""):
                    successor[field] = values.get(field)
            if not successor.get("备注说明"):
                successor["备注说明"] = f"由 {entry.get('溯源编号')} 更正而来"
        correction["status"] = "已完成"
        correction["pending"] = False
        correction["审批结论"] = correction.get("审批结论") or "同意更正"
        correction["完成说明"] = "旧编号保留供客诉核对，新编号已承接蜂场与采收关系"
        entry["更正状态"] = "已完成（旧号保留核对）"
        trace_flow.mark_complaints_corrected(entry, successor)
        if successor is not None:
            self._rehome_check_todos(entry, successor=successor)

    def _rehome_check_todos(self, entry: dict[str, Any], successor: dict[str, Any] | None) -> None:
        """更正完成后，凭原接件凭据仍可继续办理的查证待办改挂到新编号上。"""
        for todo in links.open_check_rows(entry["id"]):
            if todo.get("status") not in ("草稿", "待查证", "查证中"):
                continue
            todo["更正后溯源编号"] = (successor or {}).get("溯源编号", "")
            todo["更正后溯源ID"] = (successor or {}).get("id")
            todo["更正状态"] = "已完成"
            if successor is not None:
                todo["责任蜂场"] = successor.get("关联蜂场")
                todo["办理说明"] = (
                    f"旧号 {entry.get('溯源编号')} 保留核对，后续沿用新号 {successor.get('溯源编号')} 办理"
                )

    @staticmethod
    def cross_check(trace: dict[str, Any]) -> str:
        original_no = trace.get("原溯源编号")
        if not original_no:
            return ""
        original = links.find_trace_by_number(str(original_no))
        if original is None:
            return "原溯源编号已找不到，无法交叉核对"
        if str(original.get("关联灌装")) != str(trace.get("关联灌装")):
            return "更正前后灌装批次不一致，需人工复核"
        return (
            f"原 {original_no}（蜂场 {original.get('关联蜂场')}/采收 {original.get('关联采收')}）"
            f" → 新 {trace.get('溯源编号')}（蜂场 {trace.get('关联蜂场')}/采收 {trace.get('关联采收')}）"
        )
