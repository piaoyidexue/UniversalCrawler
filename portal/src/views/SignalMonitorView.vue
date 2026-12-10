<template>
  <div class="page">
    <div class="card-block">
      <div class="toolbar">
        <a-select
          v-model:value="filters.signal_type"
          :options="SIGNAL_TYPES"
          placeholder="信号类型"
          style="width: 170px"
          allow-clear
          @change="reload(1)"
        />
        <a-select
          v-model:value="filters.tier"
          :options="SIGNAL_TIERS"
          placeholder="证据层级"
          style="width: 140px"
          allow-clear
          @change="reload(1)"
        />
        <a-select
          v-model:value="filters.province"
          :options="PROVINCE_OPTIONS"
          placeholder="省份"
          style="width: 160px"
          allow-clear
          show-search
          @change="reload(1)"
        />
        <a-button @click="resetFilters">重置</a-button>
        <span class="muted">共 {{ total }} 条信号</span>
      </div>

      <a-spin :spinning="loading">
        <a-empty v-if="!items.length && !loading" description="暂无信号" />
        <a-list v-else :data-source="items" item-layout="vertical">
          <template #renderItem="{ item }">
            <a-list-item>
              <a-list-item-meta>
                <template #title>
                  <a-space wrap>
                    <a-tag :color="signalTypeColor(item.signal_type)">{{ signalTypeLabel(item.signal_type) }}</a-tag>
                    <a-tag :color="tierColor(item.signal_tier)">{{ tierLabel(item.signal_tier) }}</a-tag>
                    <span style="font-size: 15px">{{ item.signal_title }}</span>
                    <a-tag v-if="item.signal_strength != null" color="blue">强度 {{ item.signal_strength }}</a-tag>
                  </a-space>
                </template>
                <template #description>
                  <a-space wrap class="muted">
                    <span><BankOutlined /> {{ item.company_name }}</span>
                    <span v-if="item.province"><EnvironmentOutlined /> {{ item.province }}</span>
                    <span v-if="item.industry_code">{{ industryLabel(item.industry_code) }}</span>
                    <span><ClockCircleOutlined /> {{ fmtTime(item.occurred_at || item.detected_at) }}</span>
                  </a-space>
                </template>
              </a-list-item-meta>
              <div v-if="item.signal_summary" style="margin: 4px 0">{{ item.signal_summary }}</div>
              <template #actions>
                <a v-if="sourceUrl(item)" :href="sourceUrl(item)!" target="_blank" rel="noopener">
                  <LinkOutlined /> 查看来源
                </a>
                <span class="muted mono">检测于 {{ fmtTime(item.detected_at) }}</span>
              </template>
            </a-list-item>
          </template>
        </a-list>
      </a-spin>
      <div style="text-align: right; margin-top: 12px">
        <a-pagination
          v-model:current="page"
          v-model:page-size="size"
          :total="total"
          show-size-changer
          :show-total="(t: number) => `共 ${t} 条`"
          @change="reload()"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import {
  BankOutlined,
  ClockCircleOutlined,
  EnvironmentOutlined,
  LinkOutlined,
} from '@ant-design/icons-vue'
import { apiSignals } from '@/api'
import type { SignalFeedItem } from '@/api/types'
import {
  PROVINCE_OPTIONS,
  SIGNAL_TIERS,
  SIGNAL_TYPES,
  fmtTime,
  industryLabel,
  signalTypeColor,
  signalTypeLabel,
  tierColor,
  tierLabel,
} from '@/utils/labels'

const filters = reactive({
  signal_type: undefined as string | undefined,
  tier: undefined as string | undefined,
  province: undefined as string | undefined,
})
const items = ref<SignalFeedItem[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(20)
const loading = ref(false)

function sourceUrl(item: SignalFeedItem): string | null {
  const url = item.evidence?.source_url
  return url ? String(url) : null
}

async function reload(p = page.value) {
  loading.value = true
  try {
    const data = await apiSignals({
      signal_type: filters.signal_type,
      tier: filters.tier,
      province: filters.province,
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

function resetFilters() {
  filters.signal_type = undefined
  filters.tier = undefined
  filters.province = undefined
  reload(1)
}

onMounted(() => reload(1))
</script>