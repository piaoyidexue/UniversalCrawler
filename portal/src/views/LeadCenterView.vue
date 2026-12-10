<template>
  <div class="page">
    <div class="card-block">
      <div class="toolbar">
        <a-select
          v-model:value="filters.campaign_id"
          :options="campaignOptions"
          placeholder="全部活动"
          style="width: 220px"
          allow-clear
          @change="reload(1)"
        />
        <a-select
          v-model:value="filters.lead_level"
          :options="LEAD_LEVELS"
          placeholder="等级"
          style="width: 150px"
          allow-clear
          @change="reload(1)"
        />
        <a-select
          v-model:value="filters.lead_status"
          :options="LEAD_STATUSES"
          placeholder="状态"
          style="width: 140px"
          allow-clear
          @change="reload(1)"
        />
        <a-button @click="resetFilters">重置</a-button>
        <a-button type="primary" ghost :loading="exporting" @click="onExport">
          <DownloadOutlined /> 导出 Excel
        </a-button>
        <span class="muted">共 {{ total }} 条线索（按综合评分排序）</span>
      </div>
      <a-table
        :columns="columns"
        :data-source="items"
        :loading="loading"
        row-key="id"
        :pagination="pagination"
        @change="onTableChange"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'company_name'">
            <a @click="openDetail(record.id)">{{ record.company_name || `企业#${record.company_id}` }}</a>
          </template>
          <template v-else-if="column.key === 'total_score'">
            <strong style="font-size: 16px">{{ Number(record.total_score).toFixed(1) }}</strong>
          </template>
          <template v-else-if="column.key === 'sub_scores'">
            <span class="muted mono">
              画像{{ Number(record.fit_score).toFixed(0) }} / 意向{{ Number(record.intent_score).toFixed(0) }} / 时效{{ Number(record.freshness_score).toFixed(0) }}
            </span>
          </template>
          <template v-else-if="column.key === 'lead_level'">
            <a-tag :color="levelColor(record.lead_level)" style="font-weight: 600">{{ record.lead_level }}</a-tag>
          </template>
          <template v-else-if="column.key === 'lead_status'">
            <a-tag :color="statusColor(record.lead_status)">{{ statusLabel(record.lead_status) }}</a-tag>
          </template>
          <template v-else-if="column.key === 'created_at'">{{ fmtTime(record.created_at) }}</template>
          <template v-else-if="column.key === 'actions'">
            <a-space>
              <a-button size="small" @click="openDetail(record.id)">报告</a-button>
              <a-dropdown v-if="nextStatuses(record.lead_status).length">
                <a-button size="small" type="primary" ghost>流转 <DownOutlined /></a-button>
                <template #overlay>
                  <a-menu @click="onMenuStatus(record, $event)">
                    <a-menu-item v-for="s in nextStatuses(record.lead_status)" :key="s">
                      → {{ statusLabel(s) }}
                    </a-menu-item>
                  </a-menu>
                </template>
              </a-dropdown>
            </a-space>
          </template>
        </template>
      </a-table>
    </div>

    <a-drawer v-model:open="drawerOpen" :width="760" title="线索报告">
      <a-spin :spinning="detailLoading">
        <template v-if="detail">
          <div class="toolbar" style="justify-content: space-between">
            <a-space>
              <span style="font-size: 16px; font-weight: 600">{{ detail.company?.company_name }}</span>
              <a-tag :color="levelColor(detail.lead.lead_level)" style="font-weight: 600">
                {{ detail.lead.lead_level }} 级 · {{ Number(detail.lead.total_score).toFixed(1) }} 分
              </a-tag>
              <a-tag :color="statusColor(detail.lead.lead_status)">{{ statusLabel(detail.lead.lead_status) }}</a-tag>
            </a-space>
            <a-space>
              <a-button
                v-for="s in nextStatuses(detail.lead.lead_status)"
                :key="s"
                size="small"
                type="primary"
                ghost
                @click="onStatus(detail.lead, s)"
              >
                → {{ statusLabel(s) }}
              </a-button>
              <a-button size="small" @click="feedbackOpen = true"><LikeOutlined /> 反馈</a-button>
            </a-space>
          </div>

          <a-alert
            v-if="detail.report?.inference?.summary"
            :message="detail.report.inference.summary"
            type="info"
            show-icon
            style="margin-bottom: 12px"
          />

          <a-row :gutter="8" style="margin-bottom: 12px">
            <a-col v-for="s in scoreCards" :key="s.label" :span="6">
              <a-card size="small">
                <a-statistic :title="s.label" :value="s.value" :precision="1" />
              </a-card>
            </a-col>
          </a-row>

          <a-tabs>
            <a-tab-pane key="inference" tab="推断分析">
              <div class="section-label">命中关键词</div>
              <a-space wrap>
                <a-tag v-for="k in detail.report?.inference?.matched_keywords ?? []" :key="k" color="blue">{{ k }}</a-tag>
                <span v-if="!(detail.report?.inference?.matched_keywords ?? []).length" class="muted">无</span>
              </a-space>
              <div class="section-label">评分依据</div>
              <ul>
                <li v-for="(r, i) in detail.report?.inference?.reasons ?? []" :key="i">{{ r }}</li>
              </ul>
              <div class="section-label">跟进建议</div>
              <ul>
                <li v-for="(s, i) in detail.report?.inference?.suggestions ?? []" :key="i">{{ s }}</li>
              </ul>
              <div class="muted mono" style="margin-top: 8px">
                规则版本 {{ detail.report?.rule_version }} · 生成于 {{ fmtTime(detail.report?.generated_at) }}
              </div>
            </a-tab-pane>
            <a-tab-pane key="facts" tab="企业事实">
              <a-descriptions :column="2" size="small" bordered>
                <a-descriptions-item label="信用代码" :span="2">
                  <span class="mono">{{ detail.company?.credit_code || '-' }}</span>
                </a-descriptions-item>
                <a-descriptions-item label="行业">{{ detail.company?.industry_name || '-' }}</a-descriptions-item>
                <a-descriptions-item label="经营状态">{{ detail.company?.business_status || '-' }}</a-descriptions-item>
                <a-descriptions-item label="地区" :span="2">
                  {{ [detail.company?.province, detail.company?.city, detail.company?.district].filter(Boolean).join(' / ') || '-' }}
                </a-descriptions-item>
                <a-descriptions-item label="注册资本">{{ fmtCapital(detail.company?.registered_capital) }}</a-descriptions-item>
                <a-descriptions-item label="成立日期">{{ fmtDate(detail.company?.establish_date) }}</a-descriptions-item>
                <a-descriptions-item label="经营范围" :span="2">{{ detail.company?.business_scope || '-' }}</a-descriptions-item>
              </a-descriptions>
            </a-tab-pane>
            <a-tab-pane key="evidence" :tab="`证据链（${detail.evidence.length}）`">
              <a-empty v-if="!detail.evidence.length" description="暂无证据" />
              <div v-for="e in detail.evidence" :key="e.id" class="evidence-item">
                <div>
                  <a-tag>{{ e.evidence_type }}</a-tag>
                  <strong>{{ e.evidence_title }}</strong>
                  <a-tag v-if="e.confidence != null" color="blue" style="margin-left: 6px">
                    置信 {{ Number(e.confidence).toFixed(2) }}
                  </a-tag>
                </div>
                <div class="muted" style="margin: 4px 0; white-space: pre-wrap">{{ e.evidence_content }}</div>
                <div class="muted mono">
                  {{ fmtTime(e.published_at) }}
                  <a v-if="e.source_url" :href="e.source_url" target="_blank" rel="noopener" style="margin-left: 8px">
                    <LinkOutlined /> 原始来源
                  </a>
                </div>
              </div>
            </a-tab-pane>
          </a-tabs>
        </template>
      </a-spin>
    </a-drawer>

    <a-modal v-model:open="feedbackOpen" title="线索反馈（用于评分校准）" :confirm-loading="feedbackSaving" @ok="onFeedback">
      <a-form layout="vertical">
        <a-form-item label="评价">
          <a-radio-group v-model:value="feedbackForm.verdict">
            <a-radio-button value="useful">有用</a-radio-button>
            <a-radio-button value="useless">无用</a-radio-button>
            <a-radio-button value="converted">已转化</a-radio-button>
          </a-radio-group>
        </a-form-item>
        <a-form-item label="备注">
          <a-textarea v-model:value="feedbackForm.note" :rows="3" :maxlength="2000" placeholder="选填" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { message } from 'ant-design-vue'
import { DownOutlined, DownloadOutlined, LikeOutlined, LinkOutlined } from '@ant-design/icons-vue'
import {
  apiCampaigns,
  apiLeadDetail,
  apiLeadExport,
  apiLeadFeedback,
  apiLeadStatus,
  apiLeads,
} from '@/api'
import { errDetail } from '@/api/http'
import type { Campaign, LeadDetail, LeadItem } from '@/api/types'
import {
  LEAD_LEVELS,
  LEAD_STATUSES,
  downloadBlob,
  fmtCapital,
  fmtDate,
  fmtTime,
  levelColor,
  statusColor,
  statusLabel,
} from '@/utils/labels'

const route = useRoute()
const filters = reactive({
  campaign_id: route.query.campaign_id ? Number(route.query.campaign_id) : undefined as number | undefined,
  lead_level: undefined as string | undefined,
  lead_status: undefined as string | undefined,
})
const items = ref<LeadItem[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(20)
const loading = ref(false)
const exporting = ref(false)
const campaigns = ref<Campaign[]>([])

const drawerOpen = ref(false)
const detailLoading = ref(false)
const detail = ref<LeadDetail | null>(null)
const feedbackOpen = ref(false)
const feedbackSaving = ref(false)
const feedbackForm = reactive({ verdict: 'useful', note: '' })

const TRANSITIONS: Record<string, string[]> = {
  NEW: ['CONTACTED', 'DISQUALIFIED'],
  CONTACTED: ['QUALIFIED', 'DISQUALIFIED'],
  QUALIFIED: [],
  DISQUALIFIED: [],
}

const columns = [
  { title: '企业', key: 'company_name', ellipsis: true },
  { title: '综合评分', key: 'total_score', width: 100 },
  { title: '分项', key: 'sub_scores', width: 220 },
  { title: '等级', key: 'lead_level', width: 80 },
  { title: '状态', key: 'lead_status', width: 100 },
  { title: '创建时间', key: 'created_at', width: 150 },
  { title: '操作', key: 'actions', width: 170 },
]

const pagination = computed(() => ({
  current: page.value,
  pageSize: size.value,
  total: total.value,
  showSizeChanger: true,
  showTotal: (t: number) => `共 ${t} 条`,
}))

const campaignOptions = computed(() =>
  campaigns.value.map((c) => ({ value: c.id, label: c.campaign_name })),
)

const scoreCards = computed(() => {
  const s = detail.value?.report?.inference?.scores
  return [
    { label: '画像匹配 F', value: s?.fit ?? 0 },
    { label: '意向强度 I', value: s?.intent ?? 0 },
    { label: '时效 R', value: s?.freshness ?? 0 },
    { label: '证据质量 Q', value: s?.quality ?? 0 },
  ]
})

function nextStatuses(status: string): string[] {
  return TRANSITIONS[status] ?? []
}

function onMenuStatus(record: LeadItem, info: unknown) {
  const key = (info as { key: string | number }).key
  onStatus(record, String(key))
}

async function reload(p = page.value) {
  loading.value = true
  try {
    const data = await apiLeads({
      campaign_id: filters.campaign_id,
      lead_level: filters.lead_level,
      lead_status: filters.lead_status,
      page: p,
      size: size.value,
    })
    items.value = data.items
    total.value = data.total
    page.value = data.page
  } finally {
    loading.value = false
  }
}

function onTableChange(pag: { current?: number; pageSize?: number }) {
  size.value = pag.pageSize ?? 20
  reload(pag.current ?? 1)
}

function resetFilters() {
  filters.campaign_id = undefined
  filters.lead_level = undefined
  filters.lead_status = undefined
  reload(1)
}

async function openDetail(id: number) {
  drawerOpen.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await apiLeadDetail(id)
  } finally {
    detailLoading.value = false
  }
}

async function onStatus(record: LeadItem, target: string) {
  try {
    await apiLeadStatus(record.id, target)
    message.success(`已流转为「${statusLabel(target)}」`)
    record.lead_status = target
    if (detail.value?.lead.id === record.id) detail.value.lead.lead_status = target
  } catch (e) {
    message.error(errDetail(e, '状态流转失败'))
  }
}

async function onFeedback() {
  if (!detail.value) return
  feedbackSaving.value = true
  try {
    await apiLeadFeedback(detail.value.lead.id, feedbackForm.verdict, feedbackForm.note || undefined)
    message.success('反馈已记录')
    feedbackOpen.value = false
    feedbackForm.note = ''
  } catch (e) {
    message.error(errDetail(e, '反馈失败'))
  } finally {
    feedbackSaving.value = false
  }
}

async function onExport() {
  exporting.value = true
  try {
    const blob = await apiLeadExport(filters.campaign_id)
    downloadBlob(blob, `leads_${new Date().toISOString().slice(0, 10)}.xlsx`)
    message.success('导出成功')
  } catch (e) {
    message.error(errDetail(e, '导出失败'))
  } finally {
    exporting.value = false
  }
}

watch(
  () => route.query.campaign_id,
  (v) => {
    if (route.name === 'leads') {
      filters.campaign_id = v ? Number(v) : undefined
      reload(1)
    }
  },
)

onMounted(async () => {
  reload(1)
  campaigns.value = (await apiCampaigns(1, 100)).items
})
</script>