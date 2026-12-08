"""补测接收领域服务：接收渠道的状态流转，落单与作废联动由补测流程承担。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.supplement_flow import land_confirmed_receipt, void_pending_cases
from app.store import store


class SupplementReceiptService(BaseModuleService):
    MODULE = "supplement_receipt"
    ENTITY = "接收记录"
    OPERATION_TERM = "确认接收"
    ACTION_HOLD = None
    LIST_FIELDS = ["接收编号", "对应桥梁", "试验编号", "文件名称", "文件批次", "接收人", "接收时间", "备注说明"]
    REQUIRED_FIELDS = ["接收编号", "对应桥梁", "试验编号"]
    STATUS_ORDER = ["待确认", "已确认", "已更正", "已作废"]
    ACTION_RULES = {"确认接收": "已确认", "标记更正": "已更正", "作废接收": "已作废"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id, action):
        entry = store.find(self.MODULE, entry_id)
        if entry is not None:
            status = entry.get("status")
            if action == "确认接收" and status == "已确认":
                return None, "该接收记录已确认过，补测结论不重复落单"
            if action == "确认接收" and status == "已作废":
                return None, "已作废的接收记录不能确认"
            if action == "作废接收" and status != "待确认":
                return None, "补测结论已确认落单，不能作废；如需更正请导入更正版文件"
        return super()._run_action(entry_id, action)

    def run_action(self, entry_id, action):
        entry, message = super().run_action(entry_id, action)
        # 确认/作废提交后再联动其他模块，避免在接收记录的写事务里嵌套写库
        if entry is not None and action == "确认接收":
            land_confirmed_receipt(entry)
        elif entry is not None and action == "作废接收":
            void_pending_cases(entry)
        return entry, message
