"""补测接收渠道业务测试：来源登记、结论落单、更正冻结、签批凭据与审计。

运行方式：
    cd backend
    .venv/bin/python -m pytest tests/test_supplement_flow.py -q
"""

from __future__ import annotations

import os
import sys
import tempfile

# 使用临时文件数据库替代 :memory:，确保所有连接看到同一数据
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault(
    "WORKBENCH_DB",
    os.path.join(tempfile.mkdtemp(prefix="test_db_supplement_"), "workbench.sqlite3"),
)

from app.store import store
from app.services import supplement_flow
from app.services.supplement_receipt import SupplementReceiptService
from app.services.supplement_case import SupplementCaseService
from app.services.repair_review import RepairReviewService


def _import(content: str, *, bridge="黄河大桥", test_no="LOAD-005",
            file_name="LOAD-005补测数据vX.csv", receiver="孙宇"):
    return supplement_flow.import_supplement_file({
        "对应桥梁": bridge, "试验编号": test_no,
        "文件名称": file_name, "接收人": receiver, "内容": content,
    })


def _confirm(receipt_no: str):
    receipt = store.find_by_field("supplement_receipt", "接收编号", receipt_no)
    assert receipt is not None, f"接收记录 {receipt_no} 不存在"
    return SupplementReceiptService().run_action(receipt["id"], "确认接收")


# ===== 主场景：更正版文件冻结原审批单 =====

class TestCorrectionFreezeScenario:
    def test_correction_freezes_original_order_and_credential_states_material(self):
        """边跨偏载 2.4mm 已受理未批准，更正版 3.1mm 到达后的完整链路。"""
        # 前置：种子中 REV-0001 已受理边跨偏载 2.4mm 材料，审批人明确采用该工况，尚未批准
        review = store.find("repair_review", 1)
        assert review["status"] == "待审批"
        assert review["采用来源"] == "SRC-0001"
        assert review["采用挠度"] == "2.4mm"
        assert review["审批人"] == "张丰龙"

        # 无更正时签批检查通过
        check = supplement_flow.signoff_check(1)
        assert check["can_sign"] is True

        # 同一试验的更正版发来：边跨偏载改为 3.1mm，中跨均载未变
        content = (
            "工况名称,最大挠度,残余变形\n"
            "边跨偏载,3.1mm,0.5mm\n"
            "中跨均载,1.8mm,0.2mm\n"
        )
        result = _import(content, file_name="LOAD-005补测数据v2.csv")
        assert result["ok"], result["message"]
        # 中跨均载数值未变化，不能被重送文件再录一遍
        assert [r["工况名称"] for r in result["registered"]] == ["边跨偏载"]
        assert any(
            s["工况名称"] == "中跨均载" and s["原因"] == "数值未变化"
            for s in result["skipped"]
        )
        new_src = result["registered"][0]["来源编号"]
        mid_cases = [
            c for c in store.rows("supplement_case")
            if c["试验编号"] == "LOAD-005" and c["工况名称"] == "中跨均载"
        ]
        assert len(mid_cases) == 1, "中跨均载不应被重复登记"

        # 确认接收 → 旧材料被替代、原审批单冻结
        entry, msg = _confirm(result["receipt"]["接收编号"])
        assert entry is not None, msg
        old_src = store.find_by_field("supplement_case", "来源编号", "SRC-0001")
        assert old_src["status"] == "被替代"
        new_case = store.find_by_field("supplement_case", "来源编号", new_src)
        assert new_case["status"] == "采用中"

        review = store.find("repair_review", 1)
        assert review["status"] == "更正待确认"
        assert review["更正来源"] == new_src
        assert review["更正确认人"] == "冯工", "更正应由试验负责人确认"
        # 中跨均载没有改，不能重新冻结审批
        review2 = store.find("repair_review", 2)
        assert review2["status"] == "待审批"
        assert review2["采用来源"] == "SRC-0002"

        # 审批人继续办原单：查出此时不能签批、更正由谁确认
        check = supplement_flow.signoff_check(1)
        assert check["can_sign"] is False
        assert check["更正确认人"] == "冯工"
        assert check["pending_correction"]["来源编号"] == new_src
        assert check["pending_correction"]["最大挠度"] == "3.1mm"
        assert check["adopted"]["来源编号"] == "SRC-0001"

        # 冻结中直接批准被拦截，并说明更正由谁确认
        review_service = RepairReviewService()
        entry, msg = review_service.run_action(1, "批准")
        assert entry is None
        assert "冯工" in msg and new_src in msg

        # 更正确认后采纳 3.1mm 材料，原单回到待审批
        entry, msg = review_service.run_action(1, "确认更正")
        assert entry is not None, msg
        assert entry["采用来源"] == new_src
        assert entry["采用挠度"] == "3.1mm"
        assert entry["status"] == "待审批"

        # 批准后凭据说明实际采纳的材料
        entry, msg = review_service.run_action(1, "批准")
        assert entry is not None, msg
        assert entry["status"] == "已批准"
        assert entry["凭据编号"] == "CRED-REV-0001"
        assert new_src in entry["凭据说明"]
        assert "3.1mm" in entry["凭据说明"]
        assert "LOAD-005补测数据v2.csv" in entry["凭据说明"]

        # 仍有后续流程的审批单：REV-0001 已办结，中跨均载 REV-0002 仍待签批
        follow = supplement_flow.followups()
        follow_nos = {item["审批编号"] for item in follow["items"]}
        assert "REV-0001" not in follow_nos
        assert "REV-0002" in follow_nos

        # 下载所采用的接收来源：被替代材料仍在导出中，可供审计
        filename, csv_text = supplement_flow.build_sources_export(1)
        assert filename.startswith("REV-0001")
        assert "SRC-0001" in csv_text and "被替代" in csv_text
        assert new_src in csv_text and "采用中" in csv_text


# ===== 导入幂等与桥梁隔离 =====

class TestImportIdempotency:
    def test_same_file_reimport_registers_nothing(self):
        """同一个工况从同一文件重复导入只产生一份记录。"""
        content = "工况名称,最大挠度,残余变形\n边跨偏载,7.7mm,0.9mm\n"
        first = _import(content, file_name="LOAD-005补测数据v3.csv")
        assert first["ok"], first["message"]
        assert len(first["registered"]) == 1
        before = len(store.rows("supplement_case"))

        second = _import(content, file_name="LOAD-005补测数据v3.csv")
        assert second["ok"], second["message"]
        assert "不重复登记" in second["message"]
        assert second["registered"] == []
        assert len(store.rows("supplement_case")) == before

    def test_same_values_not_recorded_again(self):
        """不同文件但工况数值未变化 → 不再登记新来源。"""
        # 长江公路大桥 LOAD-002 边跨偏载当前采用 3.0mm/0.4mm（SRC-0003）
        content = "工况名称,最大挠度,残余变形\n边跨偏载,3.0mm,0.4mm\n"
        result = _import(content, bridge="长江公路大桥", test_no="LOAD-002",
                         file_name="LOAD-002补测数据v2.csv", receiver="钱海")
        assert result["ok"], result["message"]
        assert result["registered"] == []
        assert result["skipped"][0]["原因"] == "数值未变化"

    def test_other_bridge_same_case_not_merged(self):
        """另一座桥的同名工况不参与合并。"""
        before = [
            c for c in store.rows("supplement_case")
            if c["工况名称"] == "边跨偏载" and c["对应桥梁"] == "黄河大桥"
        ]
        content = "工况名称,最大挠度,残余变形\n边跨偏载,9.9mm,1.1mm\n"
        result = _import(content, bridge="长江公路大桥", test_no="LOAD-002",
                         file_name="LOAD-002补测数据v3.csv", receiver="钱海")
        assert result["ok"], result["message"]
        assert len(result["registered"]) == 1
        assert result["registered"][0]["对应桥梁"] == "长江公路大桥"
        after = [
            c for c in store.rows("supplement_case")
            if c["工况名称"] == "边跨偏载" and c["对应桥梁"] == "黄河大桥"
        ]
        assert len(after) == len(before), "黄河大桥的同名工况不应被合并"


# ===== 异常提交 =====

class TestAbnormalImport:
    def test_missing_meta_rejected(self):
        before_r = len(store.rows("supplement_receipt"))
        before_c = len(store.rows("supplement_case"))
        result = supplement_flow.import_supplement_file({
            "对应桥梁": "黄河大桥", "试验编号": "LOAD-005",
            "文件名称": "x.csv", "内容": "工况名称,最大挠度,残余变形\n边跨偏载,1mm,1mm\n",
        })
        assert result["ok"] is False
        assert "接收人" in result["message"]
        assert len(store.rows("supplement_receipt")) == before_r
        assert len(store.rows("supplement_case")) == before_c

    def test_non_numeric_deflection_rejected(self):
        before_c = len(store.rows("supplement_case"))
        result = _import("工况名称,最大挠度,残余变形\n边跨偏载,abc,0.3mm\n",
                         file_name="bad1.csv")
        assert result["ok"] is False
        assert "最大挠度" in result["message"]
        assert len(store.rows("supplement_case")) == before_c

    def test_unknown_test_rejected(self):
        result = _import("工况名称,最大挠度,残余变形\n边跨偏载,1mm,1mm\n",
                         test_no="LOAD-999", file_name="bad2.csv")
        assert result["ok"] is False
        assert "不存在" in result["message"]

    def test_bridge_mismatch_rejected(self):
        result = _import("工况名称,最大挠度,残余变形\n边跨偏载,1mm,1mm\n",
                         bridge="珠江跨海大桥", file_name="bad3.csv")
        assert result["ok"] is False
        assert "不一致" in result["message"]

    def test_missing_column_rejected(self):
        result = _import("工况名称,最大挠度\n边跨偏载,1mm\n", file_name="bad4.csv")
        assert result["ok"] is False
        assert "残余变形" in result["message"]

    def test_empty_content_rejected(self):
        result = _import("", file_name="bad5.csv")
        assert result["ok"] is False


# ===== 结论落单与状态守卫 =====

class TestLandingAndGuards:
    def test_new_case_conclusion_lands_in_review_list(self):
        """确认接收后，新工况的补测结论落到维修待审清单。"""
        content = "工况名称,最大挠度,残余变形\n锚固区加载,1.1mm,0.1mm\n"
        result = _import(content, file_name="LOAD-005补测数据v4.csv")
        assert result["ok"], result["message"]
        new_src = result["registered"][0]["来源编号"]
        before = len(store.rows("repair_review"))

        entry, msg = _confirm(result["receipt"]["接收编号"])
        assert entry is not None, msg
        reviews = store.rows("repair_review")
        assert len(reviews) == before + 1
        item = reviews[-1]
        assert item["工况名称"] == "锚固区加载"
        assert item["status"] == "待审批"
        assert item["采用来源"] == new_src
        assert item["采用挠度"] == "1.1mm"
        # 清单的工况关联可核对来源
        refs = store.get_cross_refs("repair_review", item["id"])
        adopt_refs = [r for r in refs["outgoing"] if r["ref_type"] == "review_adopts_case"]
        assert len(adopt_refs) == 1 and adopt_refs[0]["module"] == "supplement_case"

    def test_reconfirm_is_idempotent(self):
        """重复确认同一接收记录不重复落单。"""
        before = len(store.rows("repair_review"))
        receipt = store.find_by_field("supplement_receipt", "接收编号", "RCPT-0001")
        entry, msg = SupplementReceiptService().run_action(receipt["id"], "确认接收")
        assert entry is None
        assert "不重复落单" in msg
        assert len(store.rows("repair_review")) == before

    def test_confirmed_receipt_cannot_be_voided(self):
        receipt = store.find_by_field("supplement_receipt", "接收编号", "RCPT-0001")
        entry, msg = SupplementReceiptService().run_action(receipt["id"], "作废接收")
        assert entry is None
        assert "不能作废" in msg

    def test_void_receipt_discards_pending_cases(self):
        """待确认的接收记录作废后，其工况来源一并作废且不落单。"""
        content = "工况名称,最大挠度,残余变形\n塔顶偏移,0.8mm,0.1mm\n"
        result = _import(content, file_name="LOAD-005补测数据v5.csv")
        assert result["ok"], result["message"]
        src_no = result["registered"][0]["来源编号"]
        receipt = store.find_by_field("supplement_receipt", "接收编号",
                                      result["receipt"]["接收编号"])
        entry, msg = SupplementReceiptService().run_action(receipt["id"], "作废接收")
        assert entry is not None, msg
        case = store.find_by_field("supplement_case", "来源编号", src_no)
        assert case["status"] == "已作废"
        assert not any(
            rv.get("采用来源") == src_no for rv in store.rows("repair_review")
        )

    def test_replaced_material_kept_for_audit(self):
        """被替代材料不能作废，采用中的材料也不能作废。"""
        replaced = next(
            c for c in store.rows("supplement_case") if c["status"] == "被替代"
        )
        entry, msg = SupplementCaseService().run_action(replaced["id"], "作废材料")
        assert entry is None
        assert "审计" in msg
        adopted = next(
            c for c in store.rows("supplement_case") if c["status"] == "采用中"
        )
        entry, msg = SupplementCaseService().run_action(adopted["id"], "作废材料")
        assert entry is None
        assert "不能作废" in msg
