"""跨模块标识生成：客诉关联凭据、原接件回执、补件指纹和办理入口。

这些格式在示例数据里也要复用，所以放在不依赖数据仓库的独立模块里，
避免 seed → store → 服务之间的循环引用。
"""
from __future__ import annotations

import hashlib

CREDENTIAL_PREFIX = "CUST-LINK"

# 补件照片可以落在哪个处理入口：入口是发起查证时核定并留痕的，
# 更正前后不因溯源编号变化而更换。
ENTRY_ACCEPTED_CASE = "原案件（已受理客诉）入口"
ENTRY_TRACE_CORRECTION = "溯源更正办理入口"
ENTRY_SUCCESSOR_TRACE = "更正后溯源入口"

# 已受理但尚未关闭的客诉状态；这些状态下的原案件都能继续办理。
ACCEPTED_COMPLAINT_STATUSES = ("已受理", "查证中", "已转办", "已确认")


def make_receipt(complaint_id: object, trace_no: str) -> str:
    """原接件回执：受理时签发，用于跨更正核对同一件客诉。"""
    return f"RCPT-{complaint_id}-{trace_no}"


def make_credential(complaint_id: object, receipt: str) -> str:
    """客诉关联凭据：客服凭它受理、转办和恢复查证，更正后仍指向原案件。"""
    return f"{CREDENTIAL_PREFIX}-{complaint_id}-{receipt}"


def material_fingerprint(complaint_id: object, photo: str) -> str:
    """同一案件、同一张补件照片得到同一个指纹，用来挡住重复办理。"""
    raw = f"{complaint_id}|{photo.strip()}".encode("utf-8")
    return "MAT-" + hashlib.sha1(raw).hexdigest()[:16]
