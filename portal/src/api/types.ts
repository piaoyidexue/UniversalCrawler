// 与 Java SaaS 服务 snake_case 契约对齐的类型定义

export interface Page<T> {
  items: T[]
  total: number
  page: number
  size: number
}

export interface UserInfo {
  id: number
  tenant_id: number
  username: string
  display_name: string | null
  role: string
}

export interface TenantInfo {
  id: number
  name: string
  plan: string
}

export interface AuthResponse {
  access_token: string
  token_type: string
  expires_in: number
  user: UserInfo
  tenant: TenantInfo
}

export interface Company {
  id: number
  credit_code: string | null
  company_name: string
  normalized_name: string | null
  company_type: string | null
  industry_code: string | null
  industry_name: string | null
  province: string | null
  city: string | null
  district: string | null
  registered_address: string | null
  registered_capital: number | null
  establish_date: string | null
  business_status: string | null
  business_scope: string | null
  official_website: string | null
  data_quality_score: number | null
  first_discovered_at: string | null
  last_verified_at: string | null
}

export interface CompanyProduct {
  id: number
  company_id: number
  product_name: string
  product_category: string | null
  product_description: string | null
  target_industries: string[]
  product_features: string[]
  confidence: number | null
}

export interface CompanySignal {
  id: number
  company_id: number
  signal_type: string
  signal_tier: string
  signal_title: string
  signal_summary: string | null
  signal_strength: number | null
  occurred_at: string | null
  detected_at: string
  confidence: number | null
  evidence: Record<string, unknown>
}

export interface SourceItem {
  id: number
  source_code: string
  external_id: string | null
  source_url: string | null
  content_type: string | null
  crawl_page_id: number | null
  published_at: string | null
  fetched_at: string | null
  license_reference: string | null
}

export interface CompanyDetail {
  company: Company
  products: CompanyProduct[]
  signals: CompanySignal[]
  sources: SourceItem[]
}

export interface SignalFeedItem {
  signal_id: number
  company_id: number
  company_name: string
  signal_type: string
  signal_tier: string
  signal_title: string
  signal_summary: string | null
  signal_strength: number | null
  occurred_at: string | null
  detected_at: string
  industry_code: string | null
  province: string | null
  evidence: Record<string, unknown> | null
}

export interface Campaign {
  id: number
  campaign_name: string
  product_description: string | null
  target_industries: string[]
  target_regions: string[]
  target_company_size: Record<string, unknown>
  customer_profile: Record<string, unknown>
  scoring_config: Record<string, unknown>
  campaign_status: number
  match_status: string
  match_error: string | null
  last_matched_at: string | null
  created_at: string
  updated_at: string
}

export interface CampaignUpsert {
  campaign_name: string
  product_description?: string | null
  target_industries?: string[]
  target_regions?: string[]
  target_company_size?: Record<string, unknown>
  customer_profile?: Record<string, unknown>
  scoring_config?: Record<string, unknown>
}

export interface LeadItem {
  id: number
  campaign_id: number
  company_id: number
  company_name: string | null
  fit_score: number
  intent_score: number
  freshness_score: number
  total_score: number
  lead_level: string
  lead_status: string
  created_at: string
  followed_at: string | null
}

export interface LeadEvidence {
  id: number
  lead_id: number
  signal_id: number | null
  evidence_type: string
  evidence_title: string
  evidence_content: string | null
  source_url: string | null
  published_at: string | null
  confidence: number | null
}

export interface LeadReport {
  rule_version: string
  generated_at: string
  campaign: { id: number; name: string }
  facts: Record<string, unknown>
  inference: {
    summary: string
    total_score: number
    lead_level: string
    scores: { fit: number; intent: number; freshness: number; quality: number }
    matched_keywords: string[]
    reasons: string[]
    suggestions: string[]
  }
  evidence_chain: Record<string, unknown>[]
  signal_summary: Record<string, number>
}

export interface LeadDetail {
  lead: LeadItem & { ai_analysis: LeadReport }
  company: Company | null
  report: LeadReport
  evidence: LeadEvidence[]
}

export interface AlertRule {
  id: number
  rule_name: string
  rule_type: string
  match_value: Record<string, unknown>
  signal_types: string[]
  notify_mode: string
  enabled: boolean
  last_scanned_at: string | null
  created_at: string
}

export interface AlertRuleUpsert {
  rule_name: string
  rule_type: string
  match_value?: Record<string, unknown>
  signal_types?: string[]
  notify_mode?: string
  enabled?: boolean
}

export interface NotificationItem {
  id: number
  rule_id: number | null
  signal_id: number | null
  company_id: number | null
  notify_kind: string
  title: string
  content: string | null
  is_read: boolean
  created_at: string
}

export interface Subscription {
  plan: string
  monthly_quota: number
  used: number
  remaining: number
  month: string
  plan_quotas: Record<string, number>
}

export interface DashboardOverview {
  company_total: number
  industry_distribution: { industry_name: string; count: number }[]
  latest_signals: {
    signal_id: number
    company_id: number
    company_name: string
    signal_type: string
    signal_tier: string
    signal_title: string
    detected_at: string
  }[]
  lead_level_distribution: Record<string, number>
  lead_status_distribution: Record<string, number>
  lead_total: number
  converted_count: number
}

export interface NlqResult {
  campaign_name: string
  product_description: string
  target_industries: string[]
  target_regions: string[]
  target_company_size: Record<string, unknown>
  customer_profile: { keywords?: string[] }
  signal_types: string[]
  parsed_by: string
  confidence: number
  unparsed: boolean
}