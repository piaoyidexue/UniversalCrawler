<template>
  <div class="page">
    <a-row :gutter="12">
      <a-col :span="6">
        <a-card><a-statistic title="企业总量" :value="data?.company_total ?? 0"><template #prefix><BankOutlined /></template></a-statistic></a-card>
      </a-col>
      <a-col :span="6">
        <a-card><a-statistic title="线索总量" :value="data?.lead_total ?? 0"><template #prefix><SolutionOutlined /></template></a-statistic></a-card>
      </a-col>
      <a-col :span="6">
        <a-card><a-statistic title="已转化" :value="data?.converted_count ?? 0" :value-style="{ color: '#3f8600' }"><template #prefix><CheckCircleOutlined /></template></a-statistic></a-card>
      </a-col>
      <a-col :span="6">
        <a-card><a-statistic title="行业覆盖" :value="data?.industry_distribution.length ?? 0"><template #prefix><AppstoreOutlined /></template></a-statistic></a-card>
      </a-col>
    </a-row>

    <a-row :gutter="12" style="margin-top: 12px">
      <a-col :span="12">
        <a-card title="行业分布（企业数 Top10）" :loading="loading">
          <v-chart :option="industryOption" style="height: 300px" autoresize />
        </a-card>
      </a-col>
      <a-col :span="12">
        <a-card title="线索等级分布" :loading="loading">
          <v-chart :option="levelOption" style="height: 300px" autoresize />
        </a-card>
      </a-col>
    </a-row>

    <a-card title="最新信号" style="margin-top: 12px" :loading="loading">
      <template #extra><a-button type="link" @click="router.push('/signals')">查看全部</a-button></template>
      <a-list :data-source="data?.latest_signals ?? []" size="small">
        <template #renderItem="{ item }">
          <a-list-item>
            <a-list-item-meta>
              <template #title>
                <a-space>
                  <a-tag :color="signalTypeColor(item.signal_type)">{{ signalTypeLabel(item.signal_type) }}</a-tag>
                  <a-tag :color="tierColor(item.signal_tier)">{{ tierLabel(item.signal_tier) }}</a-tag>
                  <span>{{ item.signal_title }}</span>
                </a-space>
              </template>
              <template #description>
                <span class="muted">{{ item.company_name }} · {{ fmtTime(item.detected_at) }}</span>
              </template>
            </a-list-item-meta>
          </a-list-item>
        </template>
      </a-list>
      <a-empty v-if="!loading && !(data?.latest_signals.length)" description="暂无信号，等待采集与情报处理" />
    </a-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { BarChart, PieChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import VChart from 'vue-echarts'
import {
  AppstoreOutlined,
  BankOutlined,
  CheckCircleOutlined,
  SolutionOutlined,
} from '@ant-design/icons-vue'
import { apiDashboard } from '@/api'
import type { DashboardOverview } from '@/api/types'
import { fmtTime, signalTypeColor, signalTypeLabel, tierColor, tierLabel } from '@/utils/labels'

use([CanvasRenderer, BarChart, PieChart, GridComponent, LegendComponent, TooltipComponent])

const router = useRouter()
const loading = ref(false)
const data = ref<DashboardOverview | null>(null)

const industryOption = computed(() => ({
  tooltip: { trigger: 'axis' },
  grid: { left: 8, right: 24, top: 24, bottom: 8, containLabel: true },
  xAxis: { type: 'value' },
  yAxis: {
    type: 'category',
    data: (data.value?.industry_distribution ?? []).map((i) => i.industry_name).reverse(),
    axisLabel: { width: 160, overflow: 'truncate' },
  },
  series: [
    {
      type: 'bar',
      data: (data.value?.industry_distribution ?? []).map((i) => i.count).reverse(),
      itemStyle: { color: '#2f54eb', borderRadius: [0, 4, 4, 0] },
      barMaxWidth: 22,
    },
  ],
}))

const LEVEL_COLORS: Record<string, string> = { A: '#f5222d', B: '#fa8c16', C: '#1677ff', D: '#bfbfbf' }
const levelOption = computed(() => {
  const dist = data.value?.lead_level_distribution ?? {}
  const rows = ['A', 'B', 'C', 'D'].map((lv) => ({ name: `${lv} 级`, value: dist[lv] ?? 0, itemStyle: { color: LEVEL_COLORS[lv] } }))
  return {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0 },
    series: [
      {
        type: 'pie',
        radius: ['42%', '68%'],
        center: ['50%', '45%'],
        label: { formatter: '{b}: {c}' },
        data: rows,
      },
    ],
  }
})

onMounted(async () => {
  loading.value = true
  try {
    data.value = await apiDashboard()
  } finally {
    loading.value = false
  }
})
</script>