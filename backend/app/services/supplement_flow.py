"""补测接收渠道领域逻辑：文件导入、来源登记、结论落单、更正冻结与签批凭据。

业务流程：
1. import_supplement_file：接收补测文件，按工况登记来源（挠度、残余变形）。
   - 同一文件重复导入只产生一份来源记录（按文件批次+工况去重）。
   - 数值未变化的工况不重复登记（重送文件不会再录一遍）。
   - 另一座桥的同名工况不参与合并（按对应桥梁+试验编号隔离）。
   - 校验未通过（异常提交）时不写入任何记录。
2. land_confirmed_receipt：接收记录确认后，来源转为采用中，补测结论落入
   维修待审清单；取值被更正的工况冻结对应审批单（更正待确认）。
3. adopt_correction / issue_credential：更正确认后采纳新材料；批准时签发
   凭据，凭据说明实际采纳的材料来源。
"""
from __future__ import annotations

import csv
from datetime import datetime
import hashlib
import io
import re
from typing import Any

from app.store import store

CASE_COLUMNS = ("工况名称", "最大挠度", "残余变形")
NUMBER_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)?\s*$")
# 待审批 / 更正待确认 的审批单仍有后续流程
FOLLOWUP_STATUSES = ("待审批", "更正待确认")


def _next_no(rows: list[dict[str, Any]], field: str, prefix: str) -> str:
    max_num = 0
    for row in rows:
        text = str(row.get(field, ""))
        if text.startswith(prefix):
            try:
                max_num = max(max_num, int(text[len(prefix):]))
            except ValueError:
                continue
    return f"{prefix}{max_num + 1:04d}"


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _normalize_measure(text: Any) -> str | None:
    """把 2.4 / 2.4mm / 2.4毫米 归一成 2.4mm；非数值返回 None。"""
    match = NUMBER_PATTERN.match(str(text or ""))
    if not match:
        return None
    return f"{float(match.group(1)):g}mm"


def _parse_cases(content: str) -> tuple[list[dict[str, str]], list[str]]:
    """解析补测文件内容，返回 (工况行, 校验错误)。任一错误都阻止导入。"""
    if not content.strip():
        return [], ["文件内容为空"]
    try:
        reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    except csv.Error as exc:
        return [], [f"文件解析失败：{exc}"]
    if not reader.fieldnames:
        return [], ["文件缺少表头"]
    missing = [col for col in CASE_COLUMNS if col not in reader.fieldnames]
    if missing:
        return [], [f"文件缺少必需列：{'、'.join(missing)}"]
    rows: list[dict[str, str]] = []
    errors: list[str] = []
    for line_no, raw in enumerate(reader, start=2):
        case_name = str(raw.get("工况名称") or "").strip()
        if not case_name:
            errors.append(f"第{line_no}行工况名称为空")
            continue
        deflection = _normalize_measure(raw.get("最大挠度"))
        residual = _normalize_measure(raw.get("残余变形"))
        if deflection is None:
            errors.append(f"第{line_no}行最大挠度不是有效数值：{raw.get('最大挠度')}")
            continue
        if residual is None:
            errors.append(f"第{line_no}行残余变形不是有效数值：{raw.get('残余变形')}")
            continue
        rows.append({"工况名称": case_name, "最大挠度": deflection, "残余变形": residual})
    if not rows and not errors:
        errors.append("文件中没有有效的工况数据")
    return rows, errors


def _find_case_by_no(case_no: str) -> dict[str, Any] | None:
    for case in store.rows("supplement_case"):
        if case.get("来源编号") == case_no:
            return case
    return None


def _current_case(cases: list[dict[str, Any]], bridge: str, test_no: str,
                  case_name: str) -> dict[str, Any] | None:
    """同一座桥、同一试验、同一工况的当前来源（已登记或采用中，取最新）。"""
    matches = [
        case for case in cases
        if case.get("对应桥梁") == bridge
        and case.get("试验编号") == test_no
        and case.get("工况名称") == case_name
        and case.get("status") in ("已登记", "采用中")
    ]
    return max(matches, key=lambda case: int(case.get("id", 0)), default=None)


def import_supplement_file(values: dict[str, Any]) -> dict[str, Any]:
    """补测接收渠道入口：校验并登记一个补测文件的全部工况来源。"""
    bridge = str(values.get("对应桥梁") or "").strip()
    test_no = str(values.get("试验编号") or "").strip()
    file_name = str(values.get("文件名称") or "").strip()
    receiver = str(values.get("接收人") or "").strip()
    content = str(values.get("内容") or "")
    missing = [
        label for label, value in
        (("对应桥梁", bridge), ("试验编号", test_no), ("文件名称", file_name), ("接收人", receiver))
        if not value
    ]
    if missing:
        return {"ok": False, "message": f"缺少必填字段：{'、'.join(missing)}"}
    test = store.find_by_field("load_test", "试验编号", test_no)
    if test is None:
        return {"ok": False, "message": f"试验编号{test_no}不存在，无法接收补测文件"}
    if test.get("对应桥梁") != bridge:
        return {"ok": False,
                "message": f"对应桥梁{bridge}与试验{test_no}所属桥梁{test.get('对应桥梁')}不一致"}
    rows, errors = _parse_cases(content)
    if errors:
        return {"ok": False, "message": "补测文件校验未通过：" + "；".join(errors)}

    batch = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
    # 同一试验收到过同一文件（内容指纹一致）→ 整体幂等，不重复登记
    for receipt in store.rows("supplement_receipt"):
        if receipt.get("试验编号") == test_no and receipt.get("文件批次") == batch:
            return {
                "ok": True,
                "message": f"同一文件已接收过（接收编号{receipt['接收编号']}），不重复登记",
                "receipt": receipt,
                "registered": [],
                "skipped": [
                    {"工况名称": row["工况名称"], "原因": "同一文件重复导入"} for row in rows
                ],
                "followups": followups()["items"],
            }

    cases = store.rows("supplement_case")
    staged: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    seen_in_file: set[str] = set()
    for row in rows:
        name = row["工况名称"]
        if name in seen_in_file:
            skipped.append({"工况名称": name, "原因": "文件内重复工况"})
            continue
        seen_in_file.add(name)
        if any(
            case.get("试验编号") == test_no
            and case.get("文件批次") == batch
            and case.get("工况名称") == name
            for case in cases
        ):
            skipped.append({"工况名称": name, "原因": "同一文件已登记过该工况"})
            continue
        current = _current_case(cases, bridge, test_no, name)
        if (current is not None
                and _normalize_measure(current.get("最大挠度")) == row["最大挠度"]
                and _normalize_measure(current.get("残余变形")) == row["残余变形"]):
            skipped.append({"工况名称": name, "原因": "数值未变化"})
            continue
        staged.append(row)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with store.edit("supplement_receipt"):
        receipts = store.rows("supplement_receipt")
        receipt = {
            "id": _next_id(receipts),
            "status": "待确认", "pending": True, "abnormal": False,
            "接收编号": _next_no(receipts, "接收编号", "RCPT-"),
            "对应桥梁": bridge, "试验编号": test_no,
            "文件名称": file_name, "文件批次": batch,
            "接收人": receiver,
            "接收时间": str(values.get("接收时间") or "").strip() or now,
            "备注说明": str(values.get("备注说明") or ""),
        }
        receipts.append(receipt)
    registered: list[dict[str, Any]] = []
    with store.edit("supplement_case"):
        cases = store.rows("supplement_case")
        for row in staged:
            case = {
                "id": _next_id(cases),
                "status": "已登记", "pending": True, "abnormal": False,
                "来源编号": _next_no(cases, "来源编号", "SRC-"),
                "接收编号": receipt["接收编号"],
                "对应桥梁": bridge, "试验编号": test_no,
                "工况名称": row["工况名称"],
                "最大挠度": row["最大挠度"], "残余变形": row["残余变形"],
                "登记时间": now, "文件批次": batch,
            }
            cases.append(case)
            registered.append(case)
            store.add_cross_ref("supplement_case", case["id"],
                                "supplement_receipt", receipt["id"], "case_to_receipt")
            store.add_cross_ref("supplement_case", case["id"],
                                "load_test", test["id"], "case_to_test")
    store.add_cross_ref("supplement_receipt", receipt["id"],
                        "load_test", test["id"], "receipt_to_test")
    return {
        "ok": True,
        "message": (
            f"补测文件已接收（{receipt['接收编号']}），新登记来源{len(registered)}条，"
            f"跳过{len(skipped)}条；确认接收后结论落入维修待审清单"
        ),
        "receipt": receipt,
        "registered": registered,
        "skipped": skipped,
        "followups": followups()["items"],
    }


def land_confirmed_receipt(receipt: dict[str, Any]) -> None:
    """接收记录确认后：来源转为采用中，结论落入维修待审清单，更正冻结原单。"""
    test = store.find_by_field("load_test", "试验编号", receipt.get("试验编号", ""))
    # 更正由试验负责人确认；找不到试验记录时由接收人确认
    confirmer = (test or {}).get("试验人") or receipt.get("接收人", "")
    landed: list[dict[str, Any]] = []
    with store.edit("supplement_case"):
        cases = store.rows("supplement_case")
        for case in cases:
            if (case.get("接收编号") != receipt.get("接收编号")
                    or case.get("status") != "已登记"):
                continue
            for other in cases:
                if (other is not case
                        and other.get("status") == "采用中"
                        and other.get("试验编号") == case.get("试验编号")
                        and other.get("工况名称") == case.get("工况名称")):
                    # 旧材料被替代，但保留用于审计
                    other["status"] = "被替代"
            case["status"] = "采用中"
            case["pending"] = False
            landed.append(dict(case))
    if not landed:
        return
    with store.edit("repair_review"):
        reviews = store.rows("repair_review")
        for case in landed:
            siblings = [
                rv for rv in reviews
                if rv.get("试验编号") == case.get("试验编号")
                and rv.get("工况名称") == case.get("工况名称")
            ]
            active = next(
                (rv for rv in siblings if rv.get("status") in FOLLOWUP_STATUSES), None)
            if active is not None:
                if active.get("采用来源") == case.get("来源编号"):
                    continue  # 重复确认，结论已落单
                # 原审批请求尚未完成，冻结原单，等待更正确认
                active["status"] = "更正待确认"
                active["更正来源"] = case.get("来源编号")
                active["更正确认人"] = confirmer
                active["pending"] = True
                store.add_cross_ref("repair_review", active["id"],
                                    "supplement_case", case["id"], "review_correction_case")
            elif not any(rv.get("采用来源") == case.get("来源编号") for rv in siblings):
                item = {
                    "id": _next_id(reviews),
                    "status": "待审批", "pending": True, "abnormal": False,
                    "审批编号": _next_no(reviews, "审批编号", "REV-"),
                    "对应桥梁": case.get("对应桥梁", ""),
                    "试验编号": case.get("试验编号", ""),
                    "工况名称": case.get("工况名称", ""),
                    "采用来源": case.get("来源编号", ""),
                    "采用挠度": case.get("最大挠度", ""),
                    "残余变形": case.get("残余变形", ""),
                    "审批人": "", "凭据编号": "", "凭据说明": "",
                    "更正来源": "", "更正确认人": "",
                }
                reviews.append(item)
                store.add_cross_ref("repair_review", item["id"],
                                    "supplement_case", case["id"], "review_adopts_case")


def void_pending_cases(receipt: dict[str, Any]) -> None:
    """接收记录作废时，其尚未确认的工况来源一并作废。"""
    with store.edit("supplement_case"):
        for case in store.rows("supplement_case"):
            if (case.get("接收编号") == receipt.get("接收编号")
                    and case.get("status") == "已登记"):
                case["status"] = "已作废"
                case["pending"] = False


def adopt_correction(entry: dict[str, Any]) -> None:
    """更正确认：审批单采纳更正来源的材料取值。"""
    case = _find_case_by_no(str(entry.get("更正来源") or ""))
    if case is None:
        return
    entry["采用来源"] = case.get("来源编号", "")
    entry["采用挠度"] = case.get("最大挠度", "")
    entry["残余变形"] = case.get("残余变形", "")
    store.add_cross_ref("repair_review", entry["id"],
                        "supplement_case", case["id"], "review_adopts_case")


def issue_credential(entry: dict[str, Any]) -> None:
    """批准时签发凭据，凭据必须说明实际采纳的材料。"""
    case = _find_case_by_no(str(entry.get("采用来源") or "")) or {}
    receipt = store.find_by_field(
        "supplement_receipt", "接收编号", case.get("接收编号", "")) or {}
    entry["凭据编号"] = f"CRED-{entry.get('审批编号', '')}"
    entry["凭据说明"] = (
        f"批准{entry.get('审批编号', '')}"
        f"（{entry.get('试验编号', '')}/{entry.get('工况名称', '')}）："
        f"实际采纳材料{entry.get('采用来源', '')}，"
        f"来源文件《{receipt.get('文件名称', '未知')}》"
        f"（接收编号{receipt.get('接收编号', '未知')}），"
        f"最大挠度{entry.get('采用挠度', '')}，残余变形{entry.get('残余变形', '')}"
    )
    entry["pending"] = False


def _case_brief(case: dict[str, Any] | None) -> dict[str, Any] | None:
    if case is None:
        return None
    receipt = store.find_by_field(
        "supplement_receipt", "接收编号", case.get("接收编号", "")) or {}
    return {
        "来源编号": case.get("来源编号", ""),
        "接收编号": case.get("接收编号", ""),
        "文件名称": receipt.get("文件名称", ""),
        "工况名称": case.get("工况名称", ""),
        "最大挠度": case.get("最大挠度", ""),
        "残余变形": case.get("残余变形", ""),
        "status": case.get("status", ""),
    }


def signoff_check(entry_id: int) -> dict[str, Any] | None:
    """签批检查：审批人继续办理原单时，查出此时能否签批以及更正由谁确认。"""
    entry = store.find("repair_review", entry_id)
    if entry is None:
        return None
    status = entry.get("status", "")
    result: dict[str, Any] = {
        "审批编号": entry.get("审批编号", ""),
        "status": status,
        "adopted": _case_brief(_find_case_by_no(str(entry.get("采用来源") or ""))),
        "更正确认人": "",
        "pending_correction": None,
    }
    if status == "更正待确认":
        result.update({
            "can_sign": False,
            "更正确认人": entry.get("更正确认人", ""),
            "pending_correction": _case_brief(
                _find_case_by_no(str(entry.get("更正来源") or ""))),
            "reason": (
                f"存在待确认更正材料{entry.get('更正来源', '')}，"
                f"需更正确认人{entry.get('更正确认人', '')}确认后方可签批"
            ),
        })
    elif status == "待审批":
        result.update({"can_sign": True, "reason": "无待确认更正，可签批"})
    elif status == "已批准":
        result.update({
            "can_sign": False,
            "reason": f"审批单已批准，凭据编号{entry.get('凭据编号', '')}",
        })
    else:
        result.update({"can_sign": False, "reason": f"审批单已{status}，不能签批"})
    return result


def followups() -> dict[str, Any]:
    """仍有后续流程的审批单：待签批或待更正确认。"""
    items = []
    for entry in store.rows("repair_review"):
        status = entry.get("status")
        if status == "待审批":
            todo = "待审批人签批"
        elif status == "更正待确认":
            todo = f"待更正确认人{entry.get('更正确认人', '')}确认更正{entry.get('更正来源', '')}"
        else:
            continue
        items.append({
            "id": entry.get("id"),
            "审批编号": entry.get("审批编号", ""),
            "对应桥梁": entry.get("对应桥梁", ""),
            "试验编号": entry.get("试验编号", ""),
            "工况名称": entry.get("工况名称", ""),
            "status": status,
            "采用来源": entry.get("采用来源", ""),
            "待办说明": todo,
        })
    return {"total": len(items), "items": items}


def build_sources_export(entry_id: int) -> tuple[str, str] | None:
    """导出审批单采用工况的全部来源版本：采用中的材料与被替代材料都在内，供审计。"""
    entry = store.find("repair_review", entry_id)
    if entry is None:
        return None
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["审批编号", "试验编号", "工况名称", "来源编号", "接收编号",
                     "文件名称", "文件批次", "最大挠度", "残余变形", "材料状态", "是否采用"])
    history = [
        case for case in store.rows("supplement_case")
        if case.get("试验编号") == entry.get("试验编号")
        and case.get("工况名称") == entry.get("工况名称")
    ]
    for case in history:
        receipt = store.find_by_field(
            "supplement_receipt", "接收编号", case.get("接收编号", "")) or {}
        adopted = "是" if case.get("来源编号") == entry.get("采用来源") else "否"
        writer.writerow([
            _csv_safe(entry.get("审批编号", "")),
            _csv_safe(entry.get("试验编号", "")),
            _csv_safe(entry.get("工况名称", "")),
            _csv_safe(case.get("来源编号", "")),
            _csv_safe(case.get("接收编号", "")),
            _csv_safe(receipt.get("文件名称", "")),
            _csv_safe(case.get("文件批次", "")),
            _csv_safe(case.get("最大挠度", "")),
            _csv_safe(case.get("残余变形", "")),
            _csv_safe(case.get("status", "")),
            adopted,
        ])
    return f"{entry.get('审批编号', entry_id)}_sources.csv", output.getvalue()


def _csv_safe(value: Any) -> Any:
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else value
