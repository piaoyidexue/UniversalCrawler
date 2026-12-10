import { http } from './http'
import type {
  AlertRule,
  AlertRuleUpsert,
  AuthResponse,
  Campaign,
  CampaignUpsert,
  Company,
  CompanyDetail,
  DashboardOverview,
  LeadDetail,
  LeadItem,
  NotificationItem,
  NlqResult,
  Page,
  SignalFeedItem,
  Subscription,
} from './types'

// ---- auth ----
export const apiLogin = (username: string, password: string) =>
  http.post<AuthResponse>('/auth/login', { username, password }).then((r) => r.data)

export const apiRegister = (payload: {
  tenant_name: string
  username: string
  password: string
  display_name?: string
}) => http.post<AuthResponse>('/auth/register', payload).then((r) => r.data)

export const apiMe = () =>
  http.get<{ user: AuthResponse['user']; tenant: AuthResponse['tenant'] }>('/auth/me').then((r) => r.data)

// ---- company / signals ----
export const apiCompanies = (params: {
  keyword?: string
  industry_code?: string
  province?: string
  business_status?: string
  page?: number
  size?: number
}) => http.get<Page<Company>>('/companies', { params }).then((r) => r.data)

export const apiCompanyDetail = (id: number) =>
  http.get<CompanyDetail>(`/companies/${id}`).then((r) => r.data)

export const apiSignals = (params: {
  signal_type?: string
  tier?: string
  province?: string
  page?: number
  size?: number
}) => http.get<Page<SignalFeedItem>>('/signals', { params }).then((r) => r.data)

// ---- campaigns ----
export const apiCampaigns = (page = 1, size = 20) =>
  http.get<Page<Campaign>>('/campaigns', { params: { page, size } }).then((r) => r.data)

export const apiCampaign = (id: number) =>
  http.get<Campaign>(`/campaigns/${id}`).then((r) => r.data)

export const apiCreateCampaign = (payload: CampaignUpsert) =>
  http.post<Campaign>('/campaigns', payload).then((r) => r.data)

export const apiUpdateCampaign = (id: number, payload: CampaignUpsert) =>
  http.put<Campaign>(`/campaigns/${id}`, payload).then((r) => r.data)

export const apiDeleteCampaign = (id: number) => http.delete(`/campaigns/${id}`)

export const apiTriggerMatch = (id: number) =>
  http.post<{ task_id: number; status: string }>(`/campaigns/${id}/match`).then((r) => r.data)

export const apiNlqParse = (text: string) =>
  http.post<NlqResult>('/campaigns/nlq-parse', { text }).then((r) => r.data)

// ---- leads ----
export const apiLeads = (params: {
  campaign_id?: number
  lead_level?: string
  lead_status?: string
  page?: number
  size?: number
}) => http.get<Page<LeadItem>>('/leads', { params }).then((r) => r.data)

export const apiLeadDetail = (id: number) =>
  http.get<LeadDetail>(`/leads/${id}`).then((r) => r.data)

export const apiLeadStatus = (id: number, status: string) =>
  http.post(`/leads/${id}/status`, { status }).then((r) => r.data)

export const apiLeadFeedback = (id: number, verdict: string, note?: string) =>
  http.post(`/leads/${id}/feedback`, { verdict, note }).then((r) => r.data)

export const apiLeadExport = (campaignId?: number) =>
  http
    .get('/leads/export', {
      params: campaignId ? { campaign_id: campaignId } : {},
      responseType: 'blob',
    })
    .then((r) => r.data as Blob)

// ---- alerts / notifications ----
export const apiAlerts = (page = 1, size = 50) =>
  http.get<Page<AlertRule>>('/alerts', { params: { page, size } }).then((r) => r.data)

export const apiCreateAlert = (payload: AlertRuleUpsert) =>
  http.post<AlertRule>('/alerts', payload).then((r) => r.data)

export const apiUpdateAlert = (id: number, payload: AlertRuleUpsert) =>
  http.put<AlertRule>(`/alerts/${id}`, payload).then((r) => r.data)

export const apiDeleteAlert = (id: number) => http.delete(`/alerts/${id}`)

export const apiNotifications = (params: { is_read?: boolean; page?: number; size?: number }) =>
  http.get<Page<NotificationItem>>('/notifications', { params }).then((r) => r.data)

export const apiUnreadCount = () =>
  http.get<{ unread: number }>('/notifications/unread-count').then((r) => r.data)

export const apiMarkRead = (id: number) => http.post(`/notifications/${id}/read`)

export const apiMarkAllRead = () => http.post('/notifications/read-all')

// ---- dashboard / subscription ----
export const apiDashboard = () => http.get<DashboardOverview>('/dashboard').then((r) => r.data)

export const apiSubscription = () => http.get<Subscription>('/subscription').then((r) => r.data)