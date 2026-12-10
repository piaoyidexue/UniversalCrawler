<template>
  <div class="page">
    <a-tabs v-model:activeKey="tab">
      <a-tab-pane key="rules" tab="预警规则">
        <div class="card-block">
          <div class="toolbar">
            <a-button type="primary" @click="openEditor()"><PlusOutlined /> 新建规则</a-button>
            <span class="muted">系统每 5 分钟扫描新信号，按规则生成站内通知（实时 / 每日 / 每周摘要）</span>
          </div>
          <a-table :columns="ruleColumns" :data-source="rules" :loading="rulesLoading" row-key="id" :pagination="false">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'rule_type'">{{ ruleTypeLabel(record.rule_type) }}</template>
              <template v-else-if="column.key === 'match_value'">
                <span class="mono">{{ matchValueText(record) }}</span>
              </template>
              <template v-else-if="column.key === 'signal_types'">
                <a-tag v-for="t in record.signal_types.slice(0, 3)" :key="t" :color="signalTypeColor(t)">
                  {{ signalTypeLabel(t) }}
                </a-tag>
                <span v-if="record.signal_types.length > 3" class="muted">+{{ record.signal_types.length - 3 }}</span>
                <span v-if="!record.signal_types.length" class="muted">全部类型</span>
              </template>
              <template v-else-if="column.key === 'notify_mode'">{{ notifyLabel(record.notify_mode) }}</template>
              <template v-else-if="column.key === 'enabled'">
                <a-switch :checked="record.enabled" size="small" @change="(v: boolean) => onToggle(record, v)" />
              </template>
              <template v-else-if="column.key === 'actions'">
                <a-space>
                  <a-button size="small" @click="openEditor(record)">编辑</a-button>
                  <a-popconfirm title="确认删除该规则？" @confirm="onDeleteRule(record.id)">
                    <a-button size="small" danger>删除</a-button>
                  </a-popconfirm>
                </a-space>
              </template>
            </template>
          </a-table>
        </div>
      </a-tab-pane>

      <a-tab-pane key="notifications" tab="通知中心">
        <div class="card-block">
          <div class="toolbar">
            <a-radio-group v-model:value="readOnly" button-style="solid" @change="reloadNotes(1)">
              <a-radio-button :value="undefined">全部</a-radio-button>
              <a-radio-button :value="false">未读</a-radio-button>
              <a-radio-button :value="true">已读</a-radio-button>
            </a-radio-group>
            <a-button @click="onMarkAll">全部已读</a-button>
            <span class="muted">未读 {{ unread }} 条</span>
          </div>
          <a-spin :spinning="notesLoading">
            <a-empty v-if="!notes.length && !notesLoading" description="暂无通知" />
            <a-list v-else :data-source="notes">
              <template #renderItem="{ item }">
                <a-list-item :class="{ 'note-unread': !item.is_read }">
                  <a-list-item-meta>
                    <template #title>
                      <a-space>
                        <a-badge v-if="!item.is_read" status="processing" />
                        <a-tag :color="item.notify_kind === 'realtime' ? 'red' : 'blue'">
                          {{ kindLabel(item.notify_kind) }}
                        </a-tag>
                        <span>{{ item.title }}</span>
                      </a-space>
                    </template>
                    <template #description>
                      <div style="white-space: pre-wrap">{{ item.content }}</div>
                      <div class="muted mono" style="margin-top: 4px">{{ fmtTime(item.created_at) }}</div>
                    </template>
                  </a-list-item-meta>
                  <template #actions>
                    <a-button v-if="!item.is_read" size="small" @click="onMarkRead(item)">标为已读</a-button>
                  </template>
                </a-list-item>
              </template>
            </a-list>
          </a-spin>
          <div style="text-align: right; margin-top: 12px">
            <a-pagination
              v-model:current="notePage"
              :page-size="20"
              :total="noteTotal"
              :show-total="(t: number) => `共 ${t} 条`"
              @change="reloadNotes()"
            />
          </div>
        </div>
      </a-tab-pane>
    </a-tabs>

    <a-modal
      v-model:open="editorOpen"
      :title="editingId ? '编辑预警规则' : '新建预警规则'"
      :confirm-loading="saving"
      ok-text="保存"
      @ok="onSave"
    >
      <a-form layout="vertical">
        <a-form-item label="规则名称" required>
          <a-input v-model:value="form.rule_name" :maxlength="255" placeholder="如：辽宁采购招标实时提醒" />
        </a-form-item>
        <a-form-item label="规则类型" required>
          <a-select v-model:value="form.rule_type" :options="RULE_TYPES" @change="onTypeChange" />
        </a-form-item>
        <a-form-item v-if="form.rule_type === 'company'" label="企业 ID 列表">
          <a-select v-model:value="form.company_ids" mode="tags" placeholder="输入企业 ID 后回车" :token-separators="[',', '，']" />
        </a-form-item>
        <a-form-item v-else-if="form.rule_type === 'industry'" label="行业">
          <a-select v-model:value="form.industry_codes" :options="INDUSTRY_OPTIONS" mode="multiple" show-search option-filter-prop="label" />
        </a-form-item>
        <a-form-item v-else-if="form.rule_type === 'region'" label="省份">
          <a-select v-model:value="form.provinces" :options="PROVINCE_OPTIONS" mode="multiple" show-search />
        </a-form-item>
        <a-form-item v-else-if="form.rule_type === 'keyword'" label="关键词（命中信号标题/摘要）">
          <a-select v-model:value="form.keywords" mode="tags" :token-separators="[',', '，', ' ']" />
        </a-form-item>
        <a-form-item label="关注的信号类型（留空 = 全部）">
          <a-select v-model:value="form.signal_types" :options="SIGNAL_TYPES" mode="multiple" />
        </a-form-item>
        <a-form-item label="通知方式">
          <a-radio-group v-model:value="form.notify_mode">
            <a-radio-button v-for="m in NOTIFY_MODES" :key="m.value" :value="m.value">{{ m.label }}</a-radio-button>
          </a-radio-group>
        </a-form-item>
        <a-form-item label="启用">
          <a-switch v-model:checked="form.enabled" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import { PlusOutlined } from '@ant-design/icons-vue'
import {
  apiAlerts,
  apiCreateAlert,
  apiDeleteAlert,
  apiMarkAllRead,
  apiMarkRead,
  apiNotifications,
  apiUnreadCount,
  apiUpdateAlert,
} from '@/api'
import { errDetail } from '@/api/http'
import type { AlertRule, AlertRuleUpsert, NotificationItem } from '@/api/types'
import {
  INDUSTRY_OPTIONS,
  NOTIFY_MODES,
  PROVINCE_OPTIONS,
  RULE_TYPES,
  SIGNAL_TYPES,
  fmtTime,
  signalTypeColor,
  signalTypeLabel,
} from '@/utils/labels'

const tab = ref('rules')
const rules = ref<AlertRule[]>([])
const rulesLoading = ref(false)

const notes = ref<NotificationItem[]>([])
const noteTotal = ref(0)
const notePage = ref(1)
const notesLoading = ref(false)
const unread = ref(0)
const readOnly = ref<boolean | undefined>(undefined)

const editorOpen = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const form = reactive({
  rule_name: '',
  rule_type: 'region',
  company_ids: [] as string[],
  industry_codes: [] as string[],
  provinces: [] as string[],
  keywords: [] as string[],
  signal_types: [] as string[],
  notify_mode: 'realtime',
  enabled: true,
})

const ruleColumns = [
  { title: '规则名称', dataIndex: 'rule_name', key: 'rule_name', ellipsis: true },
  { title: '类型', key: 'rule_type', width: 100 },
  { title: '匹配条件', key: 'match_value', width: 220, ellipsis: true },
  { title: '信号类型', key: 'signal_types', width: 220 },
  { title: '通知', key: 'notify_mode', width: 90 },
  { title: '启用', key: 'enabled', width: 70 },
  { title: '操作', key: 'actions', width: 130 },
]

function ruleTypeLabel(v: string) {
  return RULE_TYPES.find((t) => t.value === v)?.label ?? v
}
function notifyLabel(v: string) {
  return NOTIFY_MODES.find((t) => t.value === v)?.label ?? v
}
function kindLabel(v: string) {
  return v === 'realtime' ? '实时' : v === 'daily' ? '每日摘要' : '每周摘要'
}
function matchValueText(rule: AlertRule): string {
  const mv = rule.match_value ?? {}
  const arr = (mv.company_ids ?? mv.industry_codes ?? mv.provinces ?? mv.keywords ?? mv.signal_types) as unknown[] | undefined
  return Array.isArray(arr) && arr.length ? arr.join('、') : '（全部）'
}

async function reloadRules() {
  rulesLoading.value = true
  try {
    rules.value = (await apiAlerts(1, 100)).items
  } finally {
    rulesLoading.value = false
  }
}

async function reloadNotes(p = notePage.value) {
  notesLoading.value = true
  try {
    const data = await apiNotifications({ is_read: readOnly.value, page: p, size: 20 })
    notes.value = data.items
    noteTotal.value = data.total
    notePage.value = data.page
    unread.value = (await apiUnreadCount()).unread
  } finally {
    notesLoading.value = false
  }
}

function openEditor(record?: AlertRule) {
  editingId.value = record?.id ?? null
  form.rule_name = record?.rule_name ?? ''
  form.rule_type = record?.rule_type ?? 'region'
  const mv = (record?.match_value ?? {}) as Record<string, unknown[]>
  form.company_ids = ((mv.company_ids ?? []) as unknown[]).map(String)
  form.industry_codes = (mv.industry_codes ?? []) as string[]
  form.provinces = (mv.provinces ?? []) as string[]
  form.keywords = (mv.keywords ?? []) as string[]
  form.signal_types = [...(record?.signal_types ?? [])]
  form.notify_mode = record?.notify_mode ?? 'realtime'
  form.enabled = record?.enabled ?? true
  editorOpen.value = true
}

function onTypeChange() {
  form.company_ids = []
  form.industry_codes = []
  form.provinces = []
  form.keywords = []
}

function buildPayload(): AlertRuleUpsert {
  let matchValue: Record<string, unknown> = {}
  if (form.rule_type === 'company') matchValue = { company_ids: form.company_ids.map(Number).filter((n) => !Number.isNaN(n)) }
  else if (form.rule_type === 'industry') matchValue = { industry_codes: form.industry_codes }
  else if (form.rule_type === 'region') matchValue = { provinces: form.provinces }
  else if (form.rule_type === 'keyword') matchValue = { keywords: form.keywords }
  else if (form.rule_type === 'signal_type') matchValue = { signal_types: form.signal_types }
  return {
    rule_name: form.rule_name.trim(),
    rule_type: form.rule_type,
    match_value: matchValue,
    signal_types: form.signal_types,
    notify_mode: form.notify_mode,
    enabled: form.enabled,
  }
}

async function onSave() {
  if (!form.rule_name.trim()) {
    message.warning('请填写规则名称')
    return
  }
  saving.value = true
  try {
    if (editingId.value) {
      await apiUpdateAlert(editingId.value, buildPayload())
      message.success('规则已更新')
    } else {
      await apiCreateAlert(buildPayload())
      message.success('规则已创建')
    }
    editorOpen.value = false
    reloadRules()
  } catch (e) {
    message.error(errDetail(e, '保存失败'))
  } finally {
    saving.value = false
  }
}

async function onToggle(record: AlertRule, enabled: boolean) {
  try {
    await apiUpdateAlert(record.id, {
      rule_name: record.rule_name,
      rule_type: record.rule_type,
      match_value: record.match_value,
      signal_types: record.signal_types,
      notify_mode: record.notify_mode,
      enabled,
    })
    record.enabled = enabled
  } catch (e) {
    message.error(errDetail(e, '更新失败'))
  }
}

async function onDeleteRule(id: number) {
  await apiDeleteAlert(id)
  message.success('规则已删除')
  reloadRules()
}

async function onMarkRead(item: NotificationItem) {
  await apiMarkRead(item.id)
  item.is_read = true
  unread.value = Math.max(unread.value - 1, 0)
}

async function onMarkAll() {
  await apiMarkAllRead()
  message.success('已全部标为已读')
  reloadNotes()
}

onMounted(() => {
  reloadRules()
  reloadNotes(1)
})
</script>

<style scoped>
.note-unread {
  background: #f0f5ff;
  border-radius: 6px;
  padding-left: 8px;
  padding-right: 8px;
}
</style>