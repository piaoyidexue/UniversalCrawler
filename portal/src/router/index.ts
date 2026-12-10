import { createRouter, createWebHashHistory } from 'vue-router'
import { getToken } from '@/api/http'

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('@/views/LoginView.vue') },
    {
      path: '/',
      component: () => import('@/layouts/MainLayout.vue'),
      children: [
        { path: '', redirect: '/dashboard' },
        { path: 'dashboard', name: 'dashboard', component: () => import('@/views/DashboardView.vue'), meta: { title: '情报驾驶舱' } },
        { path: 'companies', name: 'companies', component: () => import('@/views/CompanyLibraryView.vue'), meta: { title: '企业库' } },
        { path: 'signals', name: 'signals', component: () => import('@/views/SignalMonitorView.vue'), meta: { title: '信号监控' } },
        { path: 'campaigns', name: 'campaigns', component: () => import('@/views/CampaignsView.vue'), meta: { title: '获客活动' } },
        { path: 'leads', name: 'leads', component: () => import('@/views/LeadCenterView.vue'), meta: { title: '线索中心' } },
        { path: 'ai-finder', name: 'ai-finder', component: () => import('@/views/AiFinderView.vue'), meta: { title: 'AI 找客户' } },
        { path: 'alerts', name: 'alerts', component: () => import('@/views/AlertsView.vue'), meta: { title: '订阅预警' } },
        { path: 'subscription', name: 'subscription', component: () => import('@/views/SubscriptionView.vue'), meta: { title: '套餐配额' } },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
  ],
})

router.beforeEach((to) => {
  if (to.name !== 'login' && !getToken()) return { name: 'login' }
  if (to.name === 'login' && getToken()) return { name: 'dashboard' }
  return true
})

export default router