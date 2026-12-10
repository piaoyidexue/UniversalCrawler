<template>
  <div class="page">
    <a-row :gutter="12">
      <a-col :span="10">
        <a-card title="描述你想找的客户">
          <a-textarea
            v-model:value="text"
            :rows="4"
            :maxlength="2000"
            placeholder="例如：帮我找辽宁和山东做金属加工、可能需要数控切割设备的企业，最好是通用设备或专用设备制造行业"
          />
          <div style="margin-top: 12px">
            <a-button type="primary" :loading="parsing" :disabled="!text.trim()" @click="onParse">
              <RobotOutlined /> 解析需求
            </a-button>
            <span class="muted" style="margin-left: 8px">规则引擎解析，确认后可修改</span>
          </div>
          <a-alert
            v-if="parsed && parsed.unparsed"
            message="未能从描述中识别出结构化条件，请手动补充或直接修改右侧表单"
            type="warning"
            show-icon
            style="margin-top: 12px"
          />
          <a-alert
            v-else-if="parsed"
            :message="`解析完成（${parsed.parsed_by}，置信度 ${Number(parsed.confidence).toFixed(2)}）`"
            type="success"
            show-icon
            style="margin-top: 12px"
          />
        </a-card>

        <a-card v-if="resultCampaign" title="匹配结果" style="margin-top: 12px">
          <a-spin :spinning="matching">
            <a-result
              v-if="matchDone"
              status="success"
              :title="`匹配完成：${resultTotal} 条线索`"
              sub-title="按综合评分排序，点击可进入线索中心查看完整报告"
            >
              <template #extra>
                <a-button type="primary" @click="goLeads">进入线索中心</a-button>
              </template>
            </a-result>
            <div v-else style="text-align: center; padding: 24px">
              <LoadingOutlined style="font-size: 24px" />
              <div style="margin-top: 8px">匹配进行中（{{ matchStatusLabel }}）…</div>
            </div>
          </a-spin>
          <a-list v-if="topLeads.length" :data-source="topLeads" size="small" style="margin-top: 8px">
            <template #renderItem="{ item }">
              <a-list-item>
                <a-list-item-meta :title="item.company_name" :description="`评分 ${Number(item.total_score).toFixed(1)}`" />
                <a-tag :color="levelColor(item.lead_level)">{{ item.lead_level }}</a-tag>
              </a-list-item>
            </template>
          </a-list>
        </a-card>
      </a-col>

      <a-col :span="14">
        <a-card title="结构化筛选条件（可编辑）">
          <a-form layout="vertical" :disabled="!parsed && !manual">
            <a-form-item label="活动名称">
              <a-input v-model:value="form.campaign_name" :maxlength="255" />
            </a-form-item>
            <a-form-item label="产品/服务描述">
              <a-textarea v-model:value="form.product_description" :rows="2" />
            </a-form-item>
            <a-row :gutter="8">
              <a-col :span="12">
                <a-form-item label="目标行业">
                  <a-select v-model:value="form.target_industries" :options="INDUSTRY_OPTIONS" mode="multiple" show-search option-filter-prop="label" placeholder="不限" />
                </a-form-item>
              </a-col>
              <a-col :span="12">
                <a-form-item label="目标地区">
                  <a-select v-model:value="form.target_regions" :options="PROVINCE_OPTIONS" mode="multiple" show-search placeholder="全国" />
                </a-form-item>
              </a-col>
            </a-row>
            <a-form-item label="特征关键词">
              <a-select v-model:value="form.keywords" mode="tags" :token-separators="[',', '，', ' ']" placeholder="输入后回车" />
            </a-form-item>
            <a-space>
              <a-button type="primary" :loading="creating" :disabled="!canSubmit" @click="onCreateAndMatch">
                <ThunderboltOutlined /> 创建活动并开始匹配
              </a-button>
              <a-button :disabled="!parsed && !manual" @click="manual = true">手动填写</a-button>
            </a-space>
          </a-form>
        </a-card>
      </a-col>
    </a-row>
  </div>
</template>

<script setup lang="ts">
import { computed, onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { LoadingOutlined, RobotOutlined, ThunderboltOutlined } from '@ant-design/icons-vue'
import {
  apiCampaign,
  apiCreateCampaign,
  apiLeads,
  apiNlqParse,
  apiTriggerMatch,
} from '@/api'
import { errDetail } from '@/api/http'
import type { LeadItem, NlqResult } from '@/api/types'
import { INDUSTRY_OPTIONS, MATCH_STATUSES, PROVINCE_OPTIONS, levelColor } from '@/utils/labels'

const router = useRouter()
const text = ref('')
const parsing = ref(false)
const parsed = ref<NlqResult | null>(null)
const manual = ref(false)
const creating = ref(false)
const matching = ref(false)
const matchDone = ref(false)
const matchStatus = ref('queued')
const resultCampaign = ref<number | null>(null)
const resultTotal = ref(0)
const topLeads = ref<LeadItem[]>([])
let pollTimer: number | undefined

const form = reactive({
  campaign_name: '',
  product_description: '',
  target_industries: [] as string[],
  target_regions: [] as string[],
  keywords: [] as string[],
})

const canSubmit = computed(
  () => (parsed.value || manual.value) && form.campaign_name.trim() && form.product_description.trim(),
)
const matchStatusLabel = computed(() => MATCH_STATUSES[matchStatus.value]?.label ?? matchStatus.value)

async function onParse() {
  parsing.value = true
  try {
    const r = await apiNlqParse(text.value.trim())
    parsed.value = r
    form.campaign_name = r.campaign_name
    form.product_description = r.product_description
    form.target_industries = [...r.target_industries]
    form.target_regions = [...r.target_regions]
    form.keywords = [...(r.customer_profile?.keywords ?? [])]
  } catch (e) {
    message.error(errDetail(e, '解析失败'))
  } finally {
    parsing.value = false
  }
}

async function onCreateAndMatch() {
  creating.value = true
  try {
    const campaign = await apiCreateCampaign({
      campaign_name: form.campaign_name.trim(),
      product_description: form.product_description.trim(),
      target_industries: form.target_industries,
      target_regions: form.target_regions,
      customer_profile: form.keywords.length ? { keywords: form.keywords } : {},
    })
    resultCampaign.value = campaign.id
    matchDone.value = false
    topLeads.value = []
    try {
      await apiTriggerMatch(campaign.id)
      matching.value = true
      matchStatus.value = 'queued'
      pollTimer = window.setInterval(pollMatch, 3000)
    } catch (e) {
      const status = (e as { response?: { status?: number } }).response?.status
      if (status === 402) {
        message.error('本月线索配额已用尽，请升级套餐')
      } else {
        message.error(errDetail(e, '触发匹配失败'))
      }
    }
  } catch (e) {
    message.error(errDetail(e, '创建活动失败'))
  } finally {
    creating.value = false
  }
}

async function pollMatch() {
  if (resultCampaign.value == null) return
  try {
    const c = await apiCampaign(resultCampaign.value)
    matchStatus.value = c.match_status
    if (c.match_status === 'completed' || c.match_status === 'failed') {
      window.clearInterval(pollTimer)
      pollTimer = undefined
      matching.value = false
      if (c.match_status === 'completed') {
        const leads = await apiLeads({ campaign_id: c.id, page: 1, size: 5 })
        resultTotal.value = leads.total
        topLeads.value = leads.items
        matchDone.value = true
      } else {
        message.error(`匹配失败：${c.match_error ?? '未知错误'}`)
      }
    }
  } catch {
    /* 轮询失败静默 */
  }
}

function goLeads() {
  router.push({ path: '/leads', query: { campaign_id: String(resultCampaign.value) } })
}

onUnmounted(() => window.clearInterval(pollTimer))
</script>