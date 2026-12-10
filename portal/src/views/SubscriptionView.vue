<template>
  <div class="page">
    <a-spin :spinning="loading">
      <a-card v-if="sub" title="当前套餐">
        <a-row :gutter="16" align="middle">
          <a-col :span="8">
            <a-statistic :title="`当前套餐（${sub.month} 账期）`" :value="planLabel(sub.plan)">
              <template #prefix><CrownOutlined /></template>
            </a-statistic>
          </a-col>
          <a-col :span="16">
            <div class="muted" style="margin-bottom: 4px">
              本月线索额度：{{ sub.used }} / {{ sub.monthly_quota }}（剩余 {{ sub.remaining }}）
            </div>
            <a-progress
              :percent="Math.min(Math.round((sub.used / Math.max(sub.monthly_quota, 1)) * 100), 100)"
              :status="sub.remaining === 0 ? 'exception' : 'active'"
            />
            <div class="muted" style="margin-top: 4px">触发匹配前校验当月用量，超限将返回 402 并提示升级</div>
          </a-col>
        </a-row>
      </a-card>

      <a-row :gutter="12" style="margin-top: 12px">
        <a-col v-for="p in plans" :key="p.code" :span="8">
          <a-card :class="{ 'plan-current': sub?.plan === p.code }">
            <template #title>
              <a-space>
                {{ p.name }}
                <a-tag v-if="sub?.plan === p.code" color="blue">当前</a-tag>
              </a-space>
            </template>
            <div class="plan-quota">{{ p.quota.toLocaleString() }}</div>
            <div class="muted">条线索 / 月</div>
            <a-divider style="margin: 12px 0" />
            <ul class="plan-features">
              <li v-for="f in p.features" :key="f"><CheckOutlined style="color: #52c41a" /> {{ f }}</li>
            </ul>
            <a-button v-if="sub?.plan !== p.code" block disabled style="margin-top: 12px">
              联系商务升级（v1 暂未开放自助支付）
            </a-button>
          </a-card>
        </a-col>
      </a-row>
    </a-spin>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { CheckOutlined, CrownOutlined } from '@ant-design/icons-vue'
import { apiSubscription } from '@/api'
import type { Subscription } from '@/api/types'
import { PLAN_LABELS } from '@/utils/labels'

const loading = ref(false)
const sub = ref<Subscription | null>(null)

const plans = computed(() => {
  const quotas = sub.value?.plan_quotas ?? { FREE: 100, PRO: 1000, ENTERPRISE: 10000 }
  return [
    {
      code: 'FREE',
      name: PLAN_LABELS.FREE,
      quota: quotas.FREE ?? 100,
      features: ['企业库与信号监控', '获客活动与线索评分', '站内预警通知', 'Excel 导出'],
    },
    {
      code: 'PRO',
      name: PLAN_LABELS.PRO,
      quota: quotas.PRO ?? 1000,
      features: ['免费版全部功能', '10 倍线索额度', '每日/每周预警摘要', '优先匹配队列（规划）'],
    },
    {
      code: 'ENTERPRISE',
      name: PLAN_LABELS.ENTERPRISE,
      quota: quotas.ENTERPRISE ?? 10000,
      features: ['专业版全部功能', '100 倍线索额度', '多成员协作（规划）', '专属数据源定制（规划）'],
    },
  ]
})

function planLabel(code: string) {
  return PLAN_LABELS[code] ?? code
}

onMounted(async () => {
  loading.value = true
  try {
    sub.value = await apiSubscription()
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.plan-current {
  border-color: #2f54eb;
  box-shadow: 0 0 0 1px #2f54eb;
}
.plan-quota {
  font-size: 30px;
  font-weight: 700;
  color: #2f54eb;
}
.plan-features {
  list-style: none;
  padding: 0;
  margin: 0;
}
.plan-features li {
  margin-bottom: 6px;
}
</style>