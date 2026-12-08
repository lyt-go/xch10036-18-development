<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <!-- 补测接收渠道：文件导入 -->
    <div v-if="meta.key === 'supplement_receipt'" class="channel-panel" data-testid="import-panel">
      <h4>补测文件接收渠道</h4>
      <p class="channel-desc">
        接收补测数据文件（CSV，列：工况名称、最大挠度、残余变形），首次接收为各工况登记来源；
        同一文件重复导入只产生一份记录，确认接收后结论落入维修待审清单。
      </p>
      <div class="import-grid">
        <label class="import-item">
          <span>对应桥梁</span>
          <input v-model="importForm.对应桥梁" data-testid="import-bridge" placeholder="如：黄河大桥" />
        </label>
        <label class="import-item">
          <span>试验编号</span>
          <input v-model="importForm.试验编号" data-testid="import-test" placeholder="如：LOAD-005" />
        </label>
        <label class="import-item">
          <span>文件名称</span>
          <input v-model="importForm.文件名称" data-testid="import-filename" placeholder="默认取上传文件名" />
        </label>
        <label class="import-item">
          <span>接收人</span>
          <input v-model="importForm.接收人" data-testid="import-receiver" placeholder="接收人姓名" />
        </label>
        <label class="import-item">
          <span>补测文件</span>
          <input type="file" accept=".csv,text/csv,text/plain" data-testid="import-file" @change="onImportFile" />
        </label>
        <button class="btn primary" data-testid="import-submit" type="button" :disabled="importing" @click="submitImport">
          {{ importing ? '接收中…' : '接收补测文件' }}
        </button>
      </div>
      <div v-if="importResult" class="import-result" data-testid="import-result">
        <p :class="importResult.ok ? 'ok-text' : 'error-text'">{{ importResult.message }}</p>
        <p v-if="importResult.registered?.length">
          新登记来源：{{ importResult.registered.map((c) => `${c.来源编号}（${c.工况名称}）`).join('、') }}
        </p>
        <p v-if="importResult.skipped?.length">
          跳过：{{ importResult.skipped.map((s) => `${s.工况名称}（${s.原因}）`).join('、') }}
        </p>
      </div>
    </div>

    <!-- 维修待审清单：仍有后续流程 -->
    <div v-if="meta.key === 'repair_review'" class="channel-panel" data-testid="followup-panel">
      <h4>仍有后续流程的审批单</h4>
      <button class="btn" data-testid="load-followups" type="button" @click="loadFollowups">刷新后续流程</button>
      <ul v-if="followups.length" class="followup-list">
        <li v-for="item in followups" :key="item.审批编号">
          {{ item.审批编号 }}（{{ item.试验编号 }}/{{ item.工况名称 }}）{{ item.status }} — {{ item.待办说明 }}
        </li>
      </ul>
      <p v-else class="channel-desc">暂无待办流程</p>
    </div>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
          <th>关联</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <template v-if="meta.key === 'repair_review'">
              <button
                class="link"
                type="button"
                :data-testid="`signoff-${row.id}`"
                @click="checkSignoff(row)"
              >
                签批检查
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`download-sources-${row.id}`"
                @click="downloadSources(row)"
              >
                下载来源
              </button>
            </template>
          </td>
          <td>
            <button
              class="link"
              type="button"
              :data-testid="`cross-ref-${row.id}`"
              @click="toggleRefs(row)"
            >
              {{ expandedRow === row.id ? '收起' : '查看关联' }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 3" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <!-- 跨模块关联面板 -->
    <div v-if="expandedRow && crossRefs" class="cross-ref-panel" data-testid="cross-ref-panel">
      <h4>关联信息 - {{ crossRefs.entry?.status || '未知' }}</h4>
      <div v-if="crossRefs.total_outgoing === 0 && crossRefs.total_incoming === 0" class="cross-empty">
        暂无跨模块关联
      </div>
      <div v-if="crossRefs.total_outgoing > 0" class="cross-section">
        <h5>出向关联 ({{ crossRefs.total_outgoing }})</h5>
        <ul>
          <li v-for="ref in crossRefs.refs?.outgoing" :key="`out-${ref.module}-${ref.id}`" class="cross-item out">
            <span class="cross-type">{{ ref.ref_type }}</span>
            <span class="cross-module">{{ ref.module }}</span>
            <span class="cross-summary">{{ ref.summary || `#${ref.id}` }}</span>
          </li>
        </ul>
      </div>
      <div v-if="crossRefs.total_incoming > 0" class="cross-section">
        <h5>入向关联 ({{ crossRefs.total_incoming }})</h5>
        <ul>
          <li v-for="ref in crossRefs.refs?.incoming" :key="`in-${ref.module}-${ref.id}`" class="cross-item in">
            <span class="cross-type">{{ ref.ref_type }}</span>
            <span class="cross-module">{{ ref.module }}</span>
            <span class="cross-summary">{{ ref.summary || `#${ref.id}` }}</span>
          </li>
        </ul>
      </div>
    </div>

    <!-- 签批检查面板 -->
    <div v-if="signoff" class="cross-ref-panel" data-testid="signoff-panel">
      <h4>签批检查 — {{ signoff.审批编号 }}（{{ signoff.status }}）</h4>
      <p>
        此时能否签批：<strong :class="signoff.can_sign ? 'ok-text' : 'error-text'">
          {{ signoff.can_sign ? '可以签批' : '暂不能签批' }}
        </strong>
      </p>
      <p>{{ signoff.reason }}</p>
      <p v-if="signoff.更正确认人">更正由谁确认：{{ signoff.更正确认人 }}</p>
      <div v-if="signoff.pending_correction" class="cross-section">
        <h5>待确认更正材料</h5>
        <p>
          {{ signoff.pending_correction.来源编号 }}（{{ signoff.pending_correction.工况名称 }}，
          最大挠度 {{ signoff.pending_correction.最大挠度 }}，
          残余变形 {{ signoff.pending_correction.残余变形 }}，
          来源文件《{{ signoff.pending_correction.文件名称 }}》）
        </p>
      </div>
      <div v-if="signoff.adopted" class="cross-section">
        <h5>当前采纳材料</h5>
        <p>
          {{ signoff.adopted.来源编号 }}（{{ signoff.adopted.工况名称 }}，
          最大挠度 {{ signoff.adopted.最大挠度 }}，
          残余变形 {{ signoff.adopted.残余变形 }}，材料状态 {{ signoff.adopted.status }}）
        </p>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  fetchCrossRefs,
  importSupplementFile,
  fetchSignoffCheck,
  fetchFollowups,
  downloadReviewSources,
} from '@/api/backend-service'
import type { FollowupItem, ImportResult, SignoffResult } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

const expandedRow = ref<number | null>(null)
const crossRefs = ref<{
  entry: Record<string, unknown>
  refs: { outgoing: Array<{ module: string; id: number; ref_type: string; summary: string | null }>; incoming: Array<{ module: string; id: number; ref_type: string; summary: string | null }> }
  total_outgoing: number
  total_incoming: number
} | null>(null)

// ===== 补测接收渠道 =====
const importForm = ref({ 对应桥梁: '', 试验编号: '', 文件名称: '', 接收人: '' })
const importContent = ref('')
const importing = ref(false)
const importResult = ref<ImportResult | null>(null)

function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  if (!importForm.value.文件名称) importForm.value.文件名称 = file.name
  const reader = new FileReader()
  reader.onload = () => {
    importContent.value = String(reader.result ?? '')
  }
  reader.readAsText(file)
}

async function submitImport() {
  importing.value = true
  importResult.value = null
  errorMessage.value = ''
  try {
    const result = await importSupplementFile({
      ...importForm.value,
      内容: importContent.value,
    })
    importResult.value = result
    if (result.ok) await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补测文件接收失败'
  } finally {
    importing.value = false
  }
}

// ===== 维修待审清单 =====
const followups = ref<FollowupItem[]>([])
const signoff = ref<SignoffResult | null>(null)

async function loadFollowups() {
  errorMessage.value = ''
  try {
    const result = await fetchFollowups()
    followups.value = result.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '后续流程读取失败'
  }
}

async function checkSignoff(row: EntryRow) {
  errorMessage.value = ''
  signoff.value = null
  try {
    signoff.value = await fetchSignoffCheck(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '签批检查失败'
  }
}

async function downloadSources(row: EntryRow) {
  errorMessage.value = ''
  try {
    await downloadReviewSources(Number(row.id), `${row.审批编号}_sources.csv`)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '采用来源下载失败'
  }
}

async function toggleRefs(row: EntryRow) {
  if (expandedRow.value === row.id) {
    expandedRow.value = null
    crossRefs.value = null
    return
  }
  expandedRow.value = Number(row.id)
  crossRefs.value = null
  try {
    crossRefs.value = await fetchCrossRefs(meta.key, Number(row.id))
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '关联信息加载失败'
  }
}

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    signoff.value = null
    await reload()
    if (meta.key === 'repair_review') await loadFollowups()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(async () => {
  await reload()
  if (meta.key === 'repair_review') await loadFollowups()
})
</script>

<style scoped>
.channel-panel {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 16px;
  margin: 16px 0;
}
.channel-panel h4 {
  margin: 0 0 8px;
  font-size: 15px;
  color: #1e293b;
}
.channel-desc {
  color: #64748b;
  font-size: 13px;
  margin: 0 0 12px;
}
.import-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-end;
}
.import-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: #475569;
}
.import-item input {
  padding: 6px 8px;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  font-size: 13px;
}
.import-result {
  margin-top: 12px;
  font-size: 13px;
}
.ok-text {
  color: #15803d;
}
.followup-list {
  list-style: none;
  padding: 0;
  margin: 12px 0 0;
}
.followup-list li {
  padding: 4px 8px;
  font-size: 13px;
  color: #1d4ed8;
  background: #eff6ff;
  border-radius: 4px;
  margin-bottom: 4px;
}
.cross-ref-panel {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 16px;
  margin: 16px 0;
}
.cross-ref-panel h4 {
  margin: 0 0 12px;
  font-size: 15px;
  color: #1e293b;
}
.cross-ref-panel h5 {
  margin: 8px 0 4px;
  font-size: 13px;
  color: #64748b;
}
.cross-empty {
  color: #94a3b8;
  font-size: 13px;
  padding: 8px 0;
}
.cross-section ul {
  list-style: none;
  padding: 0;
  margin: 0;
}
.cross-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 8px;
  font-size: 13px;
  border-radius: 4px;
}
.cross-item.out {
  background: #eff6ff;
  color: #1d4ed8;
}
.cross-item.in {
  background: #f0fdf4;
  color: #15803d;
}
.cross-type {
  font-size: 11px;
  padding: 1px 6px;
  background: rgba(0,0,0,0.06);
  border-radius: 3px;
  white-space: nowrap;
}
.cross-module {
  font-weight: 600;
  white-space: nowrap;
}
.cross-summary {
  color: #475569;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>