import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export async function fetchCrossRefs(module: string, entryId: number): Promise<{
  entry: Record<string, unknown>
  refs: { outgoing: Array<{ module: string; id: number; ref_type: string; summary: string | null }>; incoming: Array<{ module: string; id: number; ref_type: string; summary: string | null }> }
  total_outgoing: number
  total_incoming: number
}> {
  const response = await request(`/api/cross/refs/${module}/${entryId}`)
  if (!response.ok) throw new Error('关联信息读取失败')
  return await response.json()
}

export async function fetchBridgeRelations(bridgeName: string): Promise<{
  bridge: Record<string, unknown>
  related: Record<string, Array<Record<string, unknown>>>
  total_links: number
}> {
  const response = await request(`/api/cross/bridge/${encodeURIComponent(bridgeName)}/relations`)
  if (!response.ok) throw new Error('桥梁关联信息读取失败')
  return await response.json()
}

export async function fetchSensorDataChain(sensorNo: string): Promise<{
  sensor: Record<string, unknown>
  data_links: Record<string, Array<Record<string, unknown>>>
  total_data_count: number
}> {
  const response = await request(`/api/cross/sensor/${encodeURIComponent(sensorNo)}/data`)
  if (!response.ok) throw new Error('传感器关联数据读取失败')
  return await response.json()
}

// ===== 补测接收渠道 =====

export type FollowupItem = {
  id: number
  审批编号: string
  对应桥梁: string
  试验编号: string
  工况名称: string
  status: string
  采用来源: string
  待办说明: string
}

export type ImportResult = {
  ok: boolean
  message: string
  receipt?: Record<string, unknown>
  registered?: Array<Record<string, unknown>>
  skipped?: Array<{ 工况名称: string; 原因: string }>
  followups?: FollowupItem[]
}

export async function importSupplementFile(
  values: Record<string, string>,
): Promise<ImportResult> {
  const response = await request('/api/supplement/import', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export type SignoffResult = {
  审批编号: string
  status: string
  can_sign: boolean
  reason: string
  更正确认人: string
  pending_correction: Record<string, string> | null
  adopted: Record<string, string> | null
}

export async function fetchSignoffCheck(entryId: number): Promise<SignoffResult> {
  const response = await request(`/api/supplement/review/${entryId}/signoff-check`)
  if (!response.ok) throw new Error('签批检查读取失败')
  return await response.json()
}

export async function fetchFollowups(): Promise<{ total: number; items: FollowupItem[] }> {
  const response = await request('/api/supplement/followups')
  if (!response.ok) throw new Error('后续流程读取失败')
  return await response.json()
}

export async function downloadReviewSources(entryId: number, fileName: string): Promise<void> {
  const response = await request(`/api/supplement/review/${entryId}/sources-export`)
  if (!response.ok) throw new Error('采用来源下载失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = fileName
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}
