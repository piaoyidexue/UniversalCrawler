<template>
  <a-layout style="min-height: 100vh">
    <a-layout-sider v-model:collapsed="collapsed" collapsible theme="dark" :width="208">
      <div class="logo">
        <RadarChartOutlined />
        <span v-if="!collapsed">企业情报线索平台</span>
      </div>
      <a-menu theme="dark" mode="inline" :selected-keys="selectedKeys" @click="onMenu">
        <a-menu-item key="dashboard"><DashboardOutlined /><span>情报驾驶舱</span></a-menu-item>
        <a-menu-item key="companies"><BankOutlined /><span>企业库</span></a-menu-item>
        <a-menu-item key="signals"><ThunderboltOutlined /><span>信号监控</span></a-menu-item>
        <a-menu-item key="campaigns"><AimOutlined /><span>获客活动</span></a-menu-item>
        <a-menu-item key="leads"><SolutionOutlined /><span>线索中心</span></a-menu-item>
        <a-menu-item key="ai-finder"><RobotOutlined /><span>AI 找客户</span></a-menu-item>
        <a-menu-item key="alerts">
          <BellOutlined /><span>订阅预警</span>
          <a-badge v-if="unread > 0" :count="unread" size="small" style="margin-left: 8px" />
        </a-menu-item>
        <a-menu-item key="subscription"><CrownOutlined /><span>套餐配额</span></a-menu-item>
      </a-menu>
    </a-layout-sider>
    <a-layout>
      <a-layout-header class="header">
        <div class="header-title">{{ route.meta.title || '' }}</div>
        <a-space :size="16">
          <a-badge :count="unread" size="small">
            <a-button shape="circle" @click="router.push('/alerts')">
              <template #icon><BellOutlined /></template>
            </a-button>
          </a-badge>
          <a-dropdown>
            <a class="user-link" @click.prevent>
              <UserOutlined /> {{ auth.displayName }}
              <a-tag color="blue" style="margin-left: 6px">{{ planLabel }}</a-tag>
            </a>
            <template #overlay>
              <a-menu>
                <a-menu-item key="tenant" disabled>
                  租户：{{ auth.tenant?.name }}（{{ auth.user?.role }}）
                </a-menu-item>
                <a-menu-divider />
                <a-menu-item key="logout" @click="onLogout"><LogoutOutlined /> 退出登录</a-menu-item>
              </a-menu>
            </template>
          </a-dropdown>
        </a-space>
      </a-layout-header>
      <a-layout-content>
        <router-view />
      </a-layout-content>
    </a-layout>
  </a-layout>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  AimOutlined,
  BankOutlined,
  BellOutlined,
  CrownOutlined,
  DashboardOutlined,
  LogoutOutlined,
  RadarChartOutlined,
  RobotOutlined,
  SolutionOutlined,
  ThunderboltOutlined,
  UserOutlined,
} from '@ant-design/icons-vue'
import { apiUnreadCount } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { PLAN_LABELS } from '@/utils/labels'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const collapsed = ref(false)
const unread = ref(0)
let timer: number | undefined

const selectedKeys = computed(() => [String(route.name ?? 'dashboard')])
const planLabel = computed(() => PLAN_LABELS[auth.tenant?.plan ?? ''] ?? auth.tenant?.plan ?? '')

function onMenu({ key }: { key: string | number }) {
  router.push({ name: String(key) })
}

function onLogout() {
  auth.logout()
  router.push('/login')
}

async function pollUnread() {
  try {
    unread.value = (await apiUnreadCount()).unread
  } catch {
    /* 401 由拦截器处理 */
  }
}

onMounted(() => {
  pollUnread()
  timer = window.setInterval(pollUnread, 60000)
  auth.refreshMe().catch(() => undefined)
})
onUnmounted(() => window.clearInterval(timer))
</script>

<style scoped>
.logo {
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: #fff;
  font-weight: 600;
  font-size: 15px;
  white-space: nowrap;
  overflow: hidden;
}
.header {
  background: #fff;
  padding: 0 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  box-shadow: 0 1px 4px rgba(0, 21, 41, 0.08);
}
.header-title {
  font-size: 16px;
  font-weight: 600;
}
.user-link {
  color: rgba(0, 0, 0, 0.85);
}
</style>