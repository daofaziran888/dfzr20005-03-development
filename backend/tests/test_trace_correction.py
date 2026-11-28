"""溯源更正与客诉查证链路测试：旧号保留、责任蜂场变更、补件入口唯一性。"""
import pytest

from app.services import service_for
from app.store import store


@pytest.fixture()
def services():
    return {
        "trace": service_for("trace_honey"),
        "correction": service_for("trace_correction"),
        "complaint": service_for("customer_fb"),
        "check": service_for("complaint_check"),
    }


@pytest.fixture()
def pending_case(services):
    """示例案件：客诉 3 受理时引用误指蜂场甲的 TRAC-1-1-3，更正申请 1 待审批。"""
    return store.find("customer_fb", 3)


def test_seed_case_is_accepted_with_snapshot(pending_case):
    assert pending_case["status"] == "已受理"
    assert pending_case["受理时溯源编号"] == "TRAC-1-1-3"
    assert pending_case["受理时责任蜂场"] == 1
    assert pending_case["原接件凭据"] == "RCPT-3-TRAC-1-1-3"
    assert pending_case["客诉关联凭据"] == "CUST-LINK-3-RCPT-3-TRAC-1-1-3"
    trace = store.find("trace_honey", 3)
    assert trace["status"] == "更正审批中"
    assert store.find("trace_correction", 1)["status"] == "待审批"


def test_supplement_photo_goes_to_accepted_case_entry_while_correction_pending(services):
    resolution = services["check"].resolve_entry(
        store.find("customer_fb", 3), store.find("trace_honey", 3)
    )
    assert resolution["办理入口"] == "原案件（已受理客诉）入口"
    # 核定前不生成新的蜂场责任派单，避免继续指向误录的甲
    assert resolution["责任蜂场"] == ""

    entry, missing = services["check"].create_entry({
        "查证事项": "核对客户补交的开盖照片",
        "补件材料": "IMG-20261120-2002.jpg",
        "关联客诉": 3, "关联溯源": 3,
        "登记编号": "CHEC-2026-002", "负责人": "客服-林主管",
    })
    assert entry is not None, missing
    assert entry["办理入口"] == "原案件（已受理客诉）入口"
    assert entry["责任蜂场"] == ""
    assert entry["原接件凭据"] == "RCPT-3-TRAC-1-1-3"


def test_supplement_cannot_be_filed_through_correction_entry(services):
    entry, missing = services["check"].create_entry({
        "查证事项": "核对补交的开盖照片",
        "补件材料": "IMG-20261120-2002.jpg",
        "关联客诉": 3, "关联溯源": 3,
        "办理入口": "溯源更正办理入口",
    })
    assert entry is None
    assert "原案件（已受理客诉）入口" in missing[0]


def test_same_supplement_only_one_active_check_during_correction(services):
    first, _ = services["check"].create_entry({
        "查证事项": "核对补交的开盖照片",
        "补件材料": "IMG-20261120-2002.jpg",
        "关联客诉": 3, "关联溯源": 3,
    })
    assert first is not None
    duplicate, missing = services["check"].create_entry({
        "查证事项": "同一张照片再发起一次",
        "补件材料": "IMG-20261120-2002.jpg",
        "关联客诉": 3, "关联溯源": 3,
    })
    assert duplicate is None
    assert "同一份补件只能有一份有效办理" in missing[0]

    # 换一张新照片仍然是新的查证
    another, _ = services["check"].create_entry({
        "查证事项": "核对另一张补件",
        "补件材料": "IMG-20261120-2003.jpg",
        "关联客诉": 3, "关联溯源": 3,
    })
    assert another is not None


def test_correction_cannot_complete_before_approval(services):
    entry, message = services["trace"].run_action(3, "完成溯源更正")
    assert entry is None
    assert "核准" in message

    entry, message = services["trace"].run_action(3, "撤销溯源")
    assert entry is None
    assert "核准" in message


def test_correction_creates_successor_that_cannot_go_live_early(services):
    approved, _ = services["correction"].run_action(1, "核准更正")
    assert approved is not None
    successor_id = approved["关联更正溯源ID"]
    successor = store.find("trace_honey", successor_id)
    assert successor["溯源编号"] == "TRAC-4-3-3"
    assert successor["关联蜂场"] == 4
    assert successor["关联采收"] == 3
    assert successor["status"] == "草稿"

    entry, message = services["trace"].run_action(successor_id, "生成溯源")
    assert entry is None
    assert "尚未撤销" in message or "作废" in message

    # 核准后、旧号作废前，补件仍走原案件入口，实际处理人可在原案件接着办
    resolution = services["check"].resolve_entry(
        store.find("customer_fb", 3), store.find("trace_honey", 3)
    )
    assert resolution["办理入口"] == "原案件（已受理客诉）入口"
    assert str(resolution["责任蜂场"]) == "4"


def test_complete_correction_retires_old_number_and_activates_new(services):
    services["correction"].run_action(1, "核准更正")
    entry, message = services["trace"].run_action(3, "完成溯源更正", {"登记编号": "TRAC-2026-003"})
    assert entry is not None, message
    assert entry["status"] == "已作废"

    successor = store.find("trace_honey", 4)
    assert successor is not None
    assert successor["status"] == "已确认"

    valid = [row for row in store.rows("trace_honey")
             if str(row.get("关联灌装")) == "3" and row["status"] == "已确认"]
    assert len(valid) == 1
    assert valid[0]["溯源编号"] == "TRAC-4-3-3"

    complaint = store.find("customer_fb", 3)
    assert complaint["受理时溯源编号"] == "TRAC-1-1-3"  # 受理时编号不动
    assert complaint["受理时照片"] == "IMG-20261112-1001.jpg"
    assert complaint["原接件凭据"] == "RCPT-3-TRAC-1-1-3"
    assert str(complaint["更正后责任蜂场"]) == "4"


def test_old_number_still_cross_checks_photo_and_receipt(services):
    services["correction"].run_action(1, "核准更正")
    services["trace"].run_action(3, "完成溯源更正")
    audit = services["check"].audit_by_trace_no("TRAC-1-1-3")
    assert audit["存在"] is True
    assert audit["status"] == "已作废"
    assert audit["客诉"][0]["受理时照片"] == "IMG-20261112-1001.jpg"
    assert audit["客诉"][0]["原接件凭据"] == "RCPT-3-TRAC-1-1-3"

    new_audit = services["check"].audit_by_trace_no("TRAC-4-3-3")
    assert new_audit["关联蜂场"] == 4
    assert new_audit["关联采收"] == 3
    assert new_audit["关联灌装"] == 3
    assert "TRAC-1-1-3" in new_audit["关系核对"]
    assert "蜂场 4" in new_audit["关系核对"]


def test_old_number_cannot_open_new_complaint(services):
    services["correction"].run_action(1, "核准更正")
    services["trace"].run_action(3, "完成溯源更正")
    entry, missing = services["complaint"].create_entry({
        "客诉内容": "新客诉想继续用旧号",
        "涉及批次": "TRAC-1-1-3",
        "处理进展": "待受理",
        "关联溯源": 3,
    })
    assert entry is None
    assert "不能作为新客诉的登记对象" in missing[0]


def test_second_complaint_on_new_number_lands_on_same_filling(services):
    services["correction"].run_action(1, "核准更正")
    services["trace"].run_action(3, "完成溯源更正")

    entry, missing = services["complaint"].create_entry({
        "客诉内容": "同批次封口复检",
        "涉及批次": "TRAC-4-3-3",
        "处理进展": "待受理",
        "关联溯源": 4,
        "登记编号": "CUST-2026-004",
        "负责人": "客服-林主管",
    })
    assert entry is not None, missing
    accepted, message = services["complaint"].run_action(
        entry["id"], "受理客诉", {"受理照片": "IMG-20261126-3001.jpg"}
    )
    assert accepted is not None, message
    assert accepted["受理时溯源编号"] == "TRAC-4-3-3"
    assert accepted["受理时责任蜂场"] == 4
    assert accepted["客诉关联凭据"].startswith("CUST-LINK-")

    first_case = store.find("customer_fb", 3)
    for case in (first_case, accepted):
        trace = store.find("trace_honey", case["关联溯源"])
        assert str(trace["关联灌装"]) == "3"


def test_complaint_can_still_be_handled_with_credential(services):
    complaint = store.find("customer_fb", 3)
    entry, message = services["complaint"].run_action(
        complaint["id"], "转办查证", {"客诉关联凭据": complaint["客诉关联凭据"]}
    )
    assert entry is not None, message
    assert entry["status"] == "已转办"

    entry, message = services["complaint"].run_action(
        complaint["id"], "恢复查证", {"客诉关联凭据": "CUST-LINK-999"}
    )
    assert entry is None
    assert "凭据与案件不符" in message


def test_supplement_after_completion_uses_new_trace(services):
    services["correction"].run_action(1, "核准更正")
    services["trace"].run_action(3, "完成溯源更正")
    resolution = services["check"].resolve_entry(
        store.find("customer_fb", 3), store.find("trace_honey", 4)
    )
    assert resolution["办理入口"] == "更正后溯源入口"
    assert str(resolution["责任蜂场"]) == "4"


def test_case_on_old_number_can_still_close_after_correction(services):
    services["correction"].run_action(1, "核准更正")
    services["trace"].run_action(3, "完成溯源更正")
    entry, message = services["complaint"].run_action(
        3, "关闭客诉", {"答复结果": "补发并按乙蜂场责任归档"}
    )
    assert entry is not None, message
    assert entry["status"] == "已确认"
    assert entry["原接件凭据"] == "RCPT-3-TRAC-1-1-3"


def test_new_field_assignment_does_not_repoint_to_wrong_apiary(services):
    """更正后新的蜂场责任派单指向乙，不再指向误录的甲。"""
    services["correction"].run_action(1, "核准更正")
    services["trace"].run_action(3, "完成溯源更正")
    todo = store.find("complaint_check", 1)
    assert str(todo["责任蜂场"]) == "4"
    assert operation_target_apiary(services, todo) == 4


def operation_target_apiary(services, todo) -> int:
    """查证待办上挂的责任蜂场就是后续派单依据，不能是旧号上误录的甲。"""
    return int(todo["责任蜂场"])


def test_revocation_keeps_number_for_lookup(services):
    trace = store.find("trace_honey", 2)
    entry, message = services["trace"].run_action(2, "申请撤销溯源", {
        "更正类型": "撤销溯源",
        "更正理由": "批次作废，客户退货",
        "申请人": "溯源员-许工",
    })
    assert entry is not None, message
    correction_id = entry["更正申请ID"]

    entry, message = services["trace"].run_action(2, "撤销溯源")
    assert entry is None
    assert "核准" in message

    approved, _ = services["correction"].run_action(correction_id, "核准更正")
    entry, message = services["trace"].run_action(2, "撤销溯源")
    assert entry is not None, message
    assert entry["status"] == "已撤回"
    assert store.find("trace_honey", 2)["溯源编号"] == "TRAC-2-2-2"
    assert store.find("trace_correction", correction_id)["status"] == "已完成"


def test_missing_correction_reason_is_rejected(services):
    entry, message = services["trace"].run_action(1, "申请撤销溯源", {
        "更正类型": "更正关联蜂场",
        "更正蜂场": "4", "更正采收": "3",
    })
    assert entry is None
    assert "更正理由" in message

    entry, message = services["trace"].run_action(1, "申请撤销溯源", {
        "更正类型": "更正关联蜂场",
        "更正蜂场": "4", "更正采收": "2",
        "更正理由": "误录",
    })
    assert entry is None
    assert "不属于" in message


def test_new_trace_on_filling_with_valid_identity_is_blocked(services):
    """一个灌装批次在同一处理时点最多一个对新客诉有效的溯源身份。"""
    entry, missing = services["trace"].create_entry({
        "关联蜂场": 1, "关联采收": 1, "关联灌装": 2,
    })
    assert entry is not None, missing  # 草稿可以先登记
    created, message = services["trace"].run_action(entry["id"], "生成溯源")
    assert created is None
    assert "只能保留一个" in message
