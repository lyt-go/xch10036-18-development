"""补测工况来源领域服务：来源记录的状态流转，替代与落单由补测流程承担。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import store


class SupplementCaseService(BaseModuleService):
    MODULE = "supplement_case"
    ENTITY = "来源记录"
    OPERATION_TERM = "登记来源"
    ACTION_HOLD = None
    LIST_FIELDS = ["来源编号", "接收编号", "对应桥梁", "试验编号", "工况名称", "最大挠度", "残余变形", "登记时间"]
    REQUIRED_FIELDS = ["来源编号", "接收编号", "工况名称"]
    STATUS_ORDER = ["已登记", "采用中", "被替代", "已作废"]
    ACTION_RULES = {"作废材料": "已作废"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id, action):
        entry = store.find(self.MODULE, entry_id)
        if entry is not None and action == "作废材料":
            status = entry.get("status")
            if status == "采用中":
                return None, "采用中的材料不能作废，需由更正版文件替代"
            if status == "被替代":
                return None, "被替代材料需保留用于审计，不能作废"
        return super()._run_action(entry_id, action)
