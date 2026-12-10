<template>
  <div class="page">
    <div class="card-block">
      <div class="toolbar">
        <a-input-search
          v-model:value="filters.keyword"
          placeholder="企业名称关键词"
          style="width: 240px"
          allow-clear
          @search="reload(1)"
        />
        <a-select
          v-model:value="filters.industry_code"
          :options="INDUSTRY_OPTIONS"
          placeholder="行业"
          style="width: 260px"
          allow-clear
          show-search
          option-filter-prop="label"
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
        <a-select
          v-model:value="filters.business_status"
          :options="statusOptions"
          placeholder="经营状态"
          style="width: 140px"
          allow-clear
          @change="reload(1)"
        />
        <a-button @click="resetFilters">重置</a-button>
        <span class="muted">共 {{ total }} 家企业</span>
      </div>
      <a-table
        :columns="columns"
        :data-source="items"
        :loading="loading"
        row-key="id"
        size="middle"
        :pagination="pagination"
        @change="onTableChange"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'company_name'">
            <a @click="openDetail(record.id)">{{ record.company_name }}</a>
          </template>
          <template v-else-if="column.key === 'industry'">
            {{ record.industry_name || industryLabel(record.industry_code) }}
          </template>
          <template v-else-if="column.key === 'region'">
            {{ [record.province, record.city].filter(Boolean).join(' / ') || '-' }}
          </template>
          <template v-else-if="column.key === 'capital'">{{ fmtCapital(record.registered_capital) }}</template>
          <template v-else-if="column.key === 'business_status'">
            <a-tag :color="record.business_status === '存续' || record.business_status === '在业' ? 'green' : 'default'">
              {{ record.business_status || '未知' }}
            </a-tag>
          </template>
          <template v-else-if="column.key === 'quality'">
            <a-progress
              :percent="Number(record.data_quality_score ?? 0)"
              size="small"
              :stroke-width="6"
              style="width: 90px"
            />
          </template>
        </template>
      </a-table>
    </div>

    <a-drawer v-model:open="drawerOpen" :width="720" :title="detail?.company.company_name ?? '企业详情'">
      <a-spin :spinning="detailLoading">
        <template v-if="detail">
          <a-tabs>
            <a-tab-pane key="profile" tab="画像">
              <a-descriptions :column="2" size="small" bordered>
                <a-descriptions-item label="统一社会信用代码" :span="2">
                  <span class="mono">{{ detail.company.credit_code || '-' }}</span>
                </a-descriptions-item>
                <a-descriptions-item label="行业">{{ detail.company.industry_name || industryLabel(detail.company.industry_code) }}</a-descriptions-item>
                <a-descriptions-item label="经营状态">{{ detail.company.business_status || '-' }}</a-descriptions-item>
                <a-descriptions-item label="地区" :span="2">
                  {{ [detail.company.province, detail.company.city, detail.company.district].filter(Boolean).join(' / ') || '-' }}
                </a-descriptions-item>
                <a-descriptions-item label="注册资本">{{ fmtCapital(detail.company.registered_capital) }}</a-descriptions-item>
                <a-descriptions-item label="成立日期">{{ fmtDate(detail.company.establish_date) }}</a-descriptions-item>
                <a-descriptions-item label="官网" :span="2">
                  <a v-if="detail.company.official_website" :href="detail.company.official_website" target="_blank" rel="noopener">
                    {{ detail.company.official_website }}
                  </a>
                  <span v-else>-</span>
                </a-descriptions-item>
                <a-descriptions-item label="经营范围" :span="2">
                  {{ detail.company.business_scope || '-' }}
                </a-descriptions-item>
                <a-descriptions-item label="首次发现">{{ fmtTime(detail.company.first_discovered_at) }}</a-descriptions-item>
                <a-descriptions-item label="最近核验">{{ fmtTime(detail.company.last_verified_at) }}</a-descriptions-item>
              </a-descriptions>
            </a-tab-pane>
            <a-tab-pane key="products" :tab="`产品（${detail.products.length}）`">
              <a-empty v-if="!detail.products.length" description="暂无产品记录" />
              <a-list v-else :data-source="detail.products" size="small">
                <template #renderItem="{ item }">
                  <a-list-item>
                    <a-list-item-meta :title="item.product_name" :description="item.product_description || item.product_category || ''" />
                    <template #actions>
                      <a-tag v-for="f in item.product_features.slice(0, 3)" :key="f">{{ f }}</a-tag>
                    </template>
                  </a-list-item>
                </template>
              </a-list>
            </a-tab-pane>
            <a-tab-pane key="signals" :tab="`信号时间线（${detail.signals.length}）`">
              <a-empty v-if="!detail.signals.length" description="暂无信号" />
              <a-timeline v-else style="margin-top: 8px">
                <a-timeline-item v-for="s in detail.signals" :key="s.id" :color="s.signal_tier === 'direct' ? 'red' : s.signal_tier === 'indirect' ? 'orange' : 'gray'">
                  <div>
                    <a-tag :color="signalTypeColor(s.signal_type)">{{ signalTypeLabel(s.signal_type) }}</a-tag>
                    <a-tag :color="tierColor(s.signal_tier)">{{ tierLabel(s.signal_tier) }}</a-tag>
                    <strong>{{ s.signal_title }}</strong>
                  </div>
                  <div class="muted" style="margin: 4px 0">{{ s.signal_summary }}</div>
                  <div class="muted mono">
                    {{ fmtTime(s.occurred_at || s.detected_at) }}
                    <a v-if="s.evidence?.source_url" :href="String(s.evidence.source_url)" target="_blank" rel="noopener" style="margin-left: 8px">来源</a>
                  </div>
                </a-timeline-item>
              </a-timeline>
            </a-tab-pane>
            <a-tab-pane key="sources" :tab="`来源追溯（${detail.sources.length}）`">
              <a-table
                :columns="sourceColumns"
                :data-source="detail.sources"
                row-key="id"
                size="small"
                :pagination="false"
              >
                <template #bodyCell="{ column, record }">
                  <template v-if="column.key === 'source_url'">
                    <a v-if="record.source_url" :href="record.source_url" target="_blank" rel="noopener">原文</a>
                    <span v-else>-</span>
                  </template>
                  <template v-else-if="column.key === 'fetched_at'">{{ fmtTime(record.fetched_at) }}</template>
                </template>
              </a-table>
            </a-tab-pane>
          </a-tabs>
        </template>
      </a-spin>
    </a-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiCompanies, apiCompanyDetail } from '@/api'
import type { Company, CompanyDetail } from '@/api/types'
import {
  INDUSTRY_OPTIONS,
  PROVINCE_OPTIONS,
  fmtCapital,
  fmtDate,
  fmtTime,
  industryLabel,
  signalTypeColor,
  signalTypeLabel,
  tierColor,
  tierLabel,
} from '@/utils/labels'

const statusOptions = ['存续', '在业', '注销', '吊销'].map((v) => ({ value: v, label: v }))

const filters = reactive({
  keyword: '',
  industry_code: undefined as string | undefined,
  province: undefined as string | undefined,
  business_status: undefined as string | undefined,
})
const items = ref<Company[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(20)
const loading = ref(false)

const drawerOpen = ref(false)
const detailLoading = ref(false)
const detail = ref<CompanyDetail | null>(null)

const columns = [
  { title: '企业名称', key: 'company_name', dataIndex: 'company_name', ellipsis: true },
  { title: '行业', key: 'industry', width: 200, ellipsis: true },
  { title: '地区', key: 'region', width: 150 },
  { title: '注册资本', key: 'capital', width: 120 },
  { title: '经营状态', key: 'business_status', width: 100 },
  { title: '数据质量', key: 'quality', width: 120 },
]
const sourceColumns = [
  { title: '来源', dataIndex: 'source_code', key: 'source_code', width: 100 },
  { title: '类型', dataIndex: 'content_type', key: 'content_type', width: 120 },
  { title: '采集时间', key: 'fetched_at', width: 150 },
  { title: '原文', key: 'source_url', width: 70 },
]

const pagination = computed(() => ({
  current: page.value,
  pageSize: size.value,
  total: total.value,
  showSizeChanger: true,
  showTotal: (t: number) => `共 ${t} 条`,
}))

async function reload(p = page.value) {
  loading.value = true
  try {
    const data = await apiCompanies({
      keyword: filters.keyword || undefined,
      industry_code: filters.industry_code,
      province: filters.province,
      business_status: filters.business_status,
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
  filters.keyword = ''
  filters.industry_code = undefined
  filters.province = undefined
  filters.business_status = undefined
  reload(1)
}

async function openDetail(id: number) {
  drawerOpen.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await apiCompanyDetail(id)
  } finally {
    detailLoading.value = false
  }
}

onMounted(() => reload(1))
</script>