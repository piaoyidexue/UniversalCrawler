<template>
  <div class="page">
    <div class="card-block">
      <div class="toolbar">
        <a-button type="primary" @click="openEditor()"><PlusOutlined /> 新建获客活动</a-button>
        <a-button @click="router.push('/ai-finder')"><RobotOutlined /> AI 找客户</a-button>
        <span class="muted">描述你的产品与目标客户特征，系统自动匹配潜在采购企业并评分</span>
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
          <template v-if="column.key === 'campaign_name'">
            <strong>{{ record.campaign_name }}</strong>
            <div class="muted" style="font-size: 12px">{{ record.product_description || '-' }}</div>
          </template>
          <template v-else-if="column.key === 'targets'">
            <div>
              <a-tag v-for="i in record.target_industries.slice(0, 3)" :key="i" color="blue">{{ i }}</a-tag>
              <span v-if="record.target_industries.length > 3" class="muted">+{{ record.target_industries.length - 3 }}</span>
            </div>
            <div class="muted" style="font-size: 12px">{{ record.target_regions.join('、') || '全国' }}</div>
          </template>
          <template v-else-if="column.key === 'match_status'">
            <a-tag :color="matchStatus(record.match_status).color">
              <LoadingOutlined v-if="record.match_status === 'queued' || record.match_status === 'running'" />
              {{ matchStatus(record.match_status).label }}
            </a-tag>
            <a-tooltip v-if="record.match_error" :title="record.match_error">
              <ExclamationCircleOutlined style="color: #f5222d" />
            </a-tooltip>
          </template>
          <template v-else-if="column.key === 'last_matched_at'">{{ fmtTime(record.last_matched_at) }}</template>
          <template v-else-if="column.key === 'actions'">
            <a-space>
              <a-button
                type="primary"
                size="small"
                :disabled="record.match_status === 'queued' || record.match_status === 'running'"
                @click="triggerMatch(record)"
              >
                <ThunderboltOutlined /> 匹配
              </a-button>
              <a-button size="small" @click="viewLeads(record.id)">线索</a-button>
              <a-button size="small" @click="openEditor(record)">编辑</a-button>
              <a-popconfirm title="删除活动将同时删除其线索，确认？" @confirm="onDelete(record.id)">
                <a-button size="small" danger>删除</a-button>
              </a-popconfirm>
            </a-space>
          </template>
        </template>
      </a-table>
    </div>

    <a-modal
      v-model:open="editorOpen"
      :title="editingId ? '编辑获客活动' : '新建获客活动'"
      :width="640"
      :confirm-loading="saving"
      ok-text="保存"
      @ok="onSave"
    >
      <a-form layout="vertical">
        <a-form-item label="活动名称" required>
          <a-input v-model:value="form.campaign_name" placeholder="如：数控设备华东获客" :maxlength="255" />
        </a-form-item>
        <a-form-item label="产品/服务描述" required>
          <a-textarea
            v-model:value="form.product_description"
            placeholder="描述你销售的产品或服务，如：数控激光切割设备，面向金属加工企业提供整机与维保"
            :rows="3"
          />
        </a-form-item>
        <a-form-item label="目标行业">
          <a-select
            v-model:value="form.target_industries"
            :options="INDUSTRY_OPTIONS"
            mode="multiple"
            placeholder="不限行业"
            show-search
            option-filter-prop="label"
          />
        </a-form-item>
        <a-form-item label="目标地区">
          <a-select
            v-model:value="form.target_regions"
            :options="PROVINCE_OPTIONS"
            mode="multiple"
            placeholder="全国"
            show-search
          />
        </a-form-item>
        <a-form-item label="客户特征关键词">
          <a-select
            v-model:value="form.keywords"
            mode="tags"
            placeholder="输入后回车，如：数控、切割、钣金"
            :token-separators="[',', '，', ' ']"
          />
        </a-form-item>
        <a-collapse ghost>
          <a-collapse-panel key="advanced" header="高级：评分权重（默认 35/35/15/15）">
            <a-space>
              <a-input-number v-model:value="form.w_fit" :min="0" :max="100" addon-before="画像" />
              <a-input-number v-model:value="form.w_intent" :min="0" :max="100" addon-before="意向" />
              <a-input-number v-model:value="form.w_fresh" :min="0" :max="100" addon-before="时效" />
              <a-input-number v-model:value="form.w_quality" :min="0" :max="100" addon-before="证据" />
            </a-space>
            <div class="muted" style="margin-top: 8px">四项权重之和须为 100；留空使用默认权重</div>
          </a-collapse-panel>
        </a-collapse>
      </a-form>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  ExclamationCircleOutlined,
  LoadingOutlined,
  PlusOutlined,
  RobotOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons-vue'
import {
  apiCampaigns,
  apiCreateCampaign,
  apiDeleteCampaign,
  apiTriggerMatch,
  apiUpdateCampaign,
  apiCampaign,
} from '@/api'
import { errDetail } from '@/api/http'
import type { Campaign, CampaignUpsert } from '@/api/types'
import { INDUSTRY_OPTIONS, MATCH_STATUSES, PROVINCE_OPTIONS, fmtTime } from '@/utils/labels'

const router = useRouter()
const items = ref<Campaign[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(20)
const loading = ref(false)

const editorOpen = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const form = reactive({
  campaign_name: '',
  product_description: '',
  target_industries: [] as string[],
  target_regions: [] as string[],
  keywords: [] as string[],
  w_fit: null as number | null,
  w_intent: null as number | null,
  w_fresh: null as number | null,
  w_quality: null as number | null,
})

let pollTimer: number | undefined

const columns = [
  { title: '活动', key: 'campaign_name' },
  { title: '目标', key: 'targets', width: 240 },
  { title: '匹配状态', key: 'match_status', width: 130 },
  { title: '最近匹配', key: 'last_matched_at', width: 150 },
  { title: '操作', key: 'actions', width: 260 },
]

const pagination = computed(() => ({
  current: page.value,
  pageSize: size.value,
  total: total.value,
  showTotal: (t: number) => `共 ${t} 条`,
}))

function matchStatus(v: string) {
  return MATCH_STATUSES[v] ?? { label: v, color: 'default' }
}

async function reload(p = page.value) {
  loading.value = true
  try {
    const data = await apiCampaigns(p, size.value)
    items.value = data.items
    total.value = data.total
    page.value = data.page
    ensurePolling()
  } finally {
    loading.value = false
  }
}

function onTableChange(pag: { current?: number; pageSize?: number }) {
  size.value = pag.pageSize ?? 20
  reload(pag.current ?? 1)
}

function openEditor(record?: Campaign) {
  editingId.value = record?.id ?? null
  form.campaign_name = record?.campaign_name ?? ''
  form.product_description = record?.product_description ?? ''
  form.target_industries = [...(record?.target_industries ?? [])]
  form.target_regions = [...(record?.target_regions ?? [])]
  const profile = (record?.customer_profile ?? {}) as { keywords?: string[] }
  form.keywords = [...(profile.keywords ?? [])]
  const weights = (record?.scoring_config as { weights?: Record<string, number> } | undefined)?.weights
  form.w_fit = weights?.fit ?? null
  form.w_intent = weights?.intent ?? null
  form.w_fresh = weights?.freshness ?? null
  form.w_quality = weights?.quality ?? null
  editorOpen.value = true
}

function buildPayload(): CampaignUpsert {
  const payload: CampaignUpsert = {
    campaign_name: form.campaign_name.trim(),
    product_description: form.product_description.trim() || undefined,
    target_industries: form.target_industries,
    target_regions: form.target_regions,
    customer_profile: form.keywords.length ? { keywords: form.keywords } : {},
  }
  if ([form.w_fit, form.w_intent, form.w_fresh, form.w_quality].some((w) => w != null)) {
    payload.scoring_config = {
      weights: {
        fit: form.w_fit ?? 35,
        intent: form.w_intent ?? 35,
        freshness: form.w_fresh ?? 15,
        quality: form.w_quality ?? 15,
      },
    }
  }
  return payload
}

async function onSave() {
  if (!form.campaign_name.trim()) {
    message.warning('请填写活动名称')
    return
  }
  if (!form.product_description.trim()) {
    message.warning('请填写产品/服务描述')
    return
  }
  saving.value = true
  try {
    if (editingId.value) {
      await apiUpdateCampaign(editingId.value, buildPayload())
      message.success('活动已更新')
    } else {
      await apiCreateCampaign(buildPayload())
      message.success('活动已创建，点击「匹配」开始寻找客户')
    }
    editorOpen.value = false
    reload()
  } catch (e) {
    message.error(errDetail(e, '保存失败'))
  } finally {
    saving.value = false
  }
}

async function onDelete(id: number) {
  await apiDeleteCampaign(id)
  message.success('活动已删除')
  reload()
}

async function triggerMatch(record: Campaign) {
  try {
    await apiTriggerMatch(record.id)
    message.success('匹配任务已入队')
    record.match_status = 'queued'
    ensurePolling()
  } catch (e) {
    const status = (e as { response?: { status?: number } }).response?.status
    if (status === 402) {
      message.error('本月线索配额已用尽，请升级套餐（见「套餐配额」）')
    } else if (status === 409) {
      message.warning('该活动已有匹配任务在进行中')
    } else {
      message.error(errDetail(e, '触发匹配失败'))
    }
  }
}

function viewLeads(id: number) {
  router.push({ path: '/leads', query: { campaign_id: String(id) } })
}

function ensurePolling() {
  const active = items.value.some((c) => c.match_status === 'queued' || c.match_status === 'running')
  if (active && pollTimer == null) {
    pollTimer = window.setInterval(pollActive, 3000)
  } else if (!active && pollTimer != null) {
    window.clearInterval(pollTimer)
    pollTimer = undefined
  }
}

async function pollActive() {
  const active = items.value.filter((c) => c.match_status === 'queued' || c.match_status === 'running')
  for (const c of active) {
    try {
      const fresh = await apiCampaign(c.id)
      Object.assign(c, fresh)
      if (fresh.match_status === 'completed') {
        message.success(`「${fresh.campaign_name}」匹配完成，可查看线索`)
      } else if (fresh.match_status === 'failed') {
        message.error(`「${fresh.campaign_name}」匹配失败：${fresh.match_error ?? '未知错误'}`)
      }
    } catch {
      /* 轮询失败静默 */
    }
  }
  ensurePolling()
}

onMounted(() => reload(1))
onUnmounted(() => window.clearInterval(pollTimer))
</script>