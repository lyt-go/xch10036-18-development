"""补测接收渠道 API：文件导入、签批检查、后续流程与采用来源下载。

路由层只做参数解析与分派，业务判断都在 app.services.supplement_flow。
注意：本路由必须注册在通用资源路由 /api/{module} 之前，
否则 /api/supplement/... 会被动态路径抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.schemas import EntryPayload
from app.services import supplement_flow

router = APIRouter(prefix="/api/supplement", tags=["补测接收渠道"])


@router.post("/import")
def import_file(payload: EntryPayload) -> dict[str, Any]:
    """接收补测文件：为各工况登记来源（挠度、残余变形），重复导入幂等。"""
    return supplement_flow.import_supplement_file(payload.values)


@router.get("/followups")
def followup_items() -> dict[str, Any]:
    """仍有后续流程的审批单（待签批 / 待更正确认）。"""
    return supplement_flow.followups()


@router.get("/review/{entry_id}/signoff-check")
def signoff_check(entry_id: int) -> dict[str, Any]:
    """签批检查：能否签批、更正由谁确认、当前采纳与待确认的材料。"""
    result = supplement_flow.signoff_check(entry_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"审批单 {entry_id} 不存在")
    return result


@router.get("/review/{entry_id}/sources-export")
def sources_export(entry_id: int) -> StreamingResponse:
    """下载审批单采用工况的接收来源（含被替代材料，供审计）。"""
    built = supplement_flow.build_sources_export(entry_id)
    if built is None:
        raise HTTPException(status_code=404, detail=f"审批单 {entry_id} 不存在")
    filename, content = built
    return StreamingResponse(
        iter([content]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
