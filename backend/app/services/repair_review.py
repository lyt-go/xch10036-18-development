"""维修待审清单领域服务：签批守卫、更正确认与凭据签发。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.supplement_flow import adopt_correction, issue_credential
from app.store import store


class RepairReviewService(BaseModuleService):
    MODULE = "repair_review"
    ENTITY = "审批单"
    OPERATION_TERM = "批准"
    ACTION_HOLD = None
    LIST_FIELDS = ["审批编号", "对应桥梁", "试验编号", "工况名称", "采用来源", "采用挠度", "残余变形", "审批人", "凭据编号", "凭据说明"]
    REQUIRED_FIELDS = ["审批编号", "试验编号", "工况名称"]
    STATUS_ORDER = ["待审批", "更正待确认", "已批准", "已退回"]
    ACTION_RULES = {"确认更正": "待审批", "批准": "已批准", "退回": "已退回"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id, action):
        entry = store.find(self.MODULE, entry_id)
        if entry is not None:
            status = entry.get("status")
            if action == "批准":
                if status == "更正待确认":
                    return None, (
                        f"存在待确认更正（更正来源{entry.get('更正来源', '')}），"
                        f"需更正确认人{entry.get('更正确认人', '')}确认后方可签批"
                    )
                if status != "待审批":
                    return None, f"审批单当前状态为{status}，不能签批"
            elif action == "确认更正":
                if status != "更正待确认":
                    return None, "审批单没有待确认的更正"
                if not entry.get("更正来源"):
                    return None, "缺少更正来源，无法确认更正"
            elif action == "退回" and status in ("已批准", "已退回"):
                return None, f"审批单已{status}，不能退回"
        return super()._run_action(entry_id, action)

    def _post_action(self, entry, action):
        if action == "确认更正":
            adopt_correction(entry)
        elif action == "批准":
            issue_credential(entry)
