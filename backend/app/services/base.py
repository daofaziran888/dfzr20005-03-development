"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。"""
from __future__ import annotations

from typing import Any

from app.store import store


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    # 终态不必是 STATUS_ORDER 的最后一项：撤销/驳回/办结都可能是终态。
    TERMINAL_STATUSES: list[str] = []
    # 动作别名只用于接口兼容，不对外暴露成前端按钮。
    ACTION_ALIASES: dict[str, str] = {}
    # 某个动作允许随请求写入的字段；写入前会经过 validate_action_values。
    ACTION_VALUE_FIELDS: dict[str, list[str]] = {}

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        """子类可覆写此方法，在创建前进行跨模块数据验证。
        Returns (ok, error_message)."""
        return True, ""

    def validate_action(self, entry: dict[str, Any], action: str) -> tuple[bool, str]:
        """子类可覆写此方法，在执行动作前进行跨模块数据验证。
        Returns (ok, error_message)."""
        return True, ""

    def validate_action_values(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> tuple[bool, str]:
        """动作携带字段的额外校验，默认放行。"""
        return True, ""

    def apply_action_values(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> None:
        for field in self.ACTION_VALUE_FIELDS.get(action, []):
            if field in values and values[field] not in (None, ""):
                entry[field] = values[field]

    def after_action(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> None:
        """状态已切换后的业务副作用，默认不做处理。"""
        return None

    def terminal_statuses(self) -> list[str]:
        if self.TERMINAL_STATUSES:
            return list(self.TERMINAL_STATUSES)
        return [self.STATUS_ORDER[-1]] if self.STATUS_ORDER else []

    def is_pending_status(self, status: str) -> bool:
        return status not in self.terminal_statuses()

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing

        ok, msg = self.validate_create(values)
        if not ok:
            return None, [msg]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = self.is_pending_status(entry["status"])
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        action = self.ACTION_ALIASES.get(action, action)
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        values = dict(values or {})
        ok, msg = self.validate_action(entry, action)
        if not ok:
            return None, msg
        ok, msg = self.validate_action_values(entry, action, values)
        if not ok:
            return None, msg

        self.apply_action_values(entry, action, values)
        entry["status"] = target
        entry["pending"] = self.is_pending_status(target)
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        self.after_action(entry, action, values)
        return entry, f"{self.ENTITY}已{action}"

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        observed = {str(row.get("status", "")) for row in rows}
        status_names = list(self.STATUS_ORDER)
        for status in sorted(observed):
            if status and status not in status_names:
                status_names.append(status)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in status_names
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }