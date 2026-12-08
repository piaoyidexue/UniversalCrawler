// 与后端 crawler/api/schemas.py 对齐的接口类型定义

// ---- 通用分页 ----
export interface PageResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

// ---- 鉴权 ----
export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
}

// ---- 任务 ----
export interface JsonApiConfig {
  pagination?: "page_param" | "none";
  page_param?: string;
  page_size_param?: string;
  page_size?: number;
  list_path?: string;
  total_path?: string | null;
  detail_url_template?: string | null;
  ok_code?: string;
}

export type TaskStatus =
  | "pending"
  | "running"
  | "paused"
  | "completed"
  | "failed"
  | "cancelled";

export interface TaskSummary {
  id: number;
  task_name: string;
  task_status: TaskStatus;
  scope: string;
  max_depth: number;
  max_pages: number;
  render_mode: string;
  save_raw: boolean;
  total_urls: number;
  crawled_urls: number;
  failed_urls: number;
  progress_percent: number;
  last_error: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface TaskCreateRequest {
  task_name: string;
  seed_urls: string[];
  scope?: "domain" | "host";
  max_depth?: number;
  max_pages?: number;
  render_mode?: "http" | "browser" | "auto";
  save_raw?: boolean;
  ignore_query_params?: string[];
  json_api_config?: JsonApiConfig | null;
}

export interface TaskCreateResponse {
  id: number;
  task_name: string;
  task_status: string;
  normalized_seeds: string[];
}

export interface DomainStat {
  domain: string;
  total: number;
  crawled: number;
  failed: number;
}

export interface ErrorStat {
  error_message: string;
  count: number;
}

export interface FetchMethodStat {
  fetch_method: string;
  count: number;
}

export interface TaskDetail extends TaskSummary {
  config: Record<string, unknown>;
  domain_stats: DomainStat[];
  top_errors: ErrorStat[];
  fetch_stats: FetchMethodStat[];
}

export interface TaskErrorItem {
  id: number;
  task_id: number | null;
  stage: string;
  error_type: string;
  message: string;
  context: Record<string, unknown>;
  created_at: string;
}

export interface TaskLogChunk {
  content: string;
  next_offset: number;
  eof: boolean;
}

// ---- URL 队列 / 页面 ----
export type UrlStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "skipped"
  | "ignored";

export interface UrlItem {
  id: number;
  url: string;
  normalized_url: string;
  domain: string;
  depth: number;
  status: UrlStatus;
  retry_count: number;
  source_url: string | null;
  last_error: string | null;
  created_at: string;
  scheduled_at: string | null;
  completed_at: string | null;
}

export interface UrlRetryResponse {
  reset_count: number;
  task_status: string;
  message: string;
}

export interface PageSummary {
  id: number;
  task_id: number;
  url: string;
  final_url: string;
  status_code: number | null;
  content_type: string | null;
  encoding: string | null;
  content_length: number | null;
  content_hash: string | null;
  compression: string;
  fetch_method: string | null;
  fetch_duration: number | null;
  fetched_at: string;
  error_message: string | null;
}

export interface PageLinkItem {
  page_id: number | null;
  url: string;
  anchor_text: string | null;
}

export interface PageDetail extends PageSummary {
  url_id: number;
  is_truncated: boolean;
  response_headers: Record<string, string>;
  raw_storage_key: string | null;
  out_links: PageLinkItem[];
  in_links: PageLinkItem[];
}

export interface PageRawResponse {
  page_id: number;
  encoding: string | null;
  compression: string;
  content_hash: string | null;
  size: number;
  text: string;
}

// ---- 结构化内容 / 解析队列 ----
export interface ContentItem {
  id: number;
  page_id: number;
  task_id: number;
  final_url: string;
  page_type: string;
  confidence: number;
  title: string | null;
  description: string | null;
  author: string | null;
  publish_time: string | null;
  language: string | null;
  parser_version: string;
  parsed_at: string;
}

export interface ContentVersion extends ContentItem {
  content: string | null;
  metadata: Record<string, unknown>;
}

export interface ParseTaskItem {
  id: number;
  page_id: number;
  final_url: string | null;
  parser_type: string;
  parser_version: string;
  status: string;
  retry_count: number;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface ReparseResponse {
  created_count: number;
  parser_version: string;
  message: string;
}

// ---- 仪表盘 / 系统运维 ----
export interface TaskStatusStat {
  status: string;
  count: number;
}

export interface HourlyStat {
  hour: number;
  count: number;
}

export interface DailyStat {
  day: string;
  pages: number;
  contents: number;
}

export interface PageTypeStat {
  page_type: string;
  count: number;
}

export interface CasStats {
  total_bytes: number;
  unique_hashes: number;
  stored_bytes: number;
  object_count: number;
  orphan_objects: number;
  dedup_ratio: number;
}

export interface DashboardStats {
  tasks: TaskStatusStat[];
  total_pages: number;
  total_contents: number;
  today_pages: number;
  today_trend: HourlyStat[];
  daily_trend: DailyStat[];
  page_types: PageTypeStat[];
  parse_queue_backlog: number;
  parse_running: number;
  cas: CasStats;
}

export interface WorkerStatus {
  dispatcher_alive: boolean;
  dispatcher_running_tasks: number;
  crawl_zombies: number;
  parse_pending: number;
  parse_retry: number;
  parse_running: number;
  parse_completed_1h: number;
  parse_rate_per_min: number;
  parse_zombies: number;
}

export interface MaintenanceResult {
  action: string;
  affected_count: number;
  message: string;
}

export interface GcResponse {
  orphan_count: number;
  referenced_count: number;
  total_objects: number;
  dry_run: boolean;
  message: string;
}

export interface SecurityPolicy {
  allowed_schemes: string[];
  blocked_networks: string[];
  ssrf_allowed_hosts: string[];
  download_maxsize: number;
  robots_obey: boolean;
  playwright_max_contexts: number;
  playwright_max_pages_per_context: number;
  playwright_navigation_timeout_ms: number;
}

// ---- 自主调度（M7）----
export type ScheduleType = "interval" | "cron";

export interface ScheduleTaskConfig {
  seed_urls: string[];
  scope?: "domain" | "host";
  max_depth?: number;
  max_pages?: number;
  render_mode?: "http" | "browser" | "auto";
  save_raw?: boolean;
  ignore_query_params?: string[];
  json_api_config?: JsonApiConfig | null;
}

export interface ScheduleCreateRequest {
  name: string;
  schedule_type: ScheduleType;
  interval_seconds?: number | null;
  cron_expr?: string | null;
  task_config: ScheduleTaskConfig;
}

export interface ScheduleItem {
  id: number;
  name: string;
  schedule_type: string;
  interval_seconds: number | null;
  cron_expr: string | null;
  task_config: ScheduleTaskConfig;
  enabled: boolean;
  next_run_at: string;
  last_run_at: string | null;
  last_task_id: number | null;
  last_task_status: string | null;
  run_count: number;
  created_at: string;
}

export interface ScheduleCreateResponse {
  id: number;
  name: string;
  next_run_at: string;
  message: string;
}

export interface ScheduleRunItem {
  id: number;
  triggered_at: string;
  task_id: number | null;
  task_name: string | null;
  task_status: string | null;
  status: string; // triggered / skipped / failed
  error_message: string | null;
}

export interface ScheduleRunResponse {
  schedule_id: number;
  status: string;
  task_id: number | null;
  reason: string | null;
  message: string;
}

// ---- 志愿填报数据 ----
export interface GaokaoOverview {
  counts: Record<string, number>;
  total_rows: number;
  running: boolean;
  running_job_id: number | null;
  last_job: GaokaoSyncJob | null;
  config: GaokaoSyncConfig | null;
}

export interface GaokaoSyncJob {
  id: number;
  status: string; // running / success / failed
  trigger: string; // manual / schedule
  started_at: string;
  finished_at: string | null;
  error_message: string | null;
  stats: Record<string, { rows?: number; seconds?: number }>;
}

export interface GaokaoSyncConfig {
  enabled: boolean;
  interval_hours: number;
  last_run_at: string | null;
  last_run_status: string | null;
  updated_at: string;
}

export interface GaokaoCollege {
  id: number;
  school_id: number;
  name: string | null;
  code_enroll: string | null;
  province_id: string | null;
  province_name: string | null;
  city_name: string | null;
  level_name: string | null;
  type_name: string | null;
  nature_name: string | null;
  f985: boolean | null;
  f211: boolean | null;
  dual_class_name: string | null;
  belong: string | null;
  num_doctor: string | null;
  num_master: string | null;
  a_subject: string | null;
  dualclass: number | null;
  nation_feature: number | null;
}

export interface GaokaoSpecial {
  id: number;
  special_id: number;
  name: string | null;
  level2_name: string | null;
  level3_name: string | null;
  code: string | null;
}

export interface GaokaoCollegeSpecial {
  id: number;
  school_id: number;
  special_id: number;
  special_name: string | null;
  level2_name: string | null;
  level3_name: string | null;
  code: string | null;
  limit_year: string | null;
  year: number | null;
  nation_feature: string | null;
  province_feature: string | null;
  is_important: string | null;
  nation_first_class: string | null;
  xueke_rank: string | null;
  xueke_rank_score: string | null;
  ruanke_rank: string | null;
  ruanke_level: string | null;
}

export interface GaokaoScoreSpecial {
  id: number;
  source_id: string | null;
  school_id: number | null;
  spe_id: number | null;
  special_id: number | null;
  special_group: string | null;
  spname: string | null;
  level2_name: string | null;
  level3_name: string | null;
  local_province_name: string | null;
  local_type_name: string | null;
  local_batch_name: string | null;
  year: number | null;
  average: number | null;
  min: number | null;
  max: number | null;
  min_section: number | null;
  proscore: string | null;
  sg_info: string | null;
  sg_name: string | null;
  sg_type: number | null;
  sg_sxk: string | null;
  zslx_name: string | null;
  info: string | null;
}

export interface GaokaoScoreProvince {
  id: number;
  school_id: number | null;
  name: string | null;
  local_province_name: string | null;
  local_type_name: string | null;
  local_batch_id: string | null;
  local_batch_name: string | null;
  year: number | null;
  average: string | null;
  min: number | null;
  filing: number | null;
  diff: number | null;
  proscore: number | null;
  min_section: number | null;
  sg_info: string | null;
  sg_name: string | null;
  sg_type: number | null;
  sg_sxk: string | null;
  zslx_name: string | null;
  special_group: string | null;
}

export interface GaokaoScoreSection {
  id: number;
  province_id: number;
  year: number;
  type_id: number;
  level_id: number;
  batch_name: string | null;
  score: string;
  num: number | null;
  total: number | null;
  rank_range: string | null;
  controlscore: string | null;
  appositive_fraction: unknown;
}

// ---- 快速查找（院校/专业关键词 → 分数、学科排名、相关政策聚合）----

export interface QuickSearchAdmission {
  school_id: number;
  year: number | null;
  local_province_name: string | null;
  local_type_name: string | null;
  local_batch_name: string | null;
  min: number | null;
  min_section: number | null;
}

export interface QuickSearchCatalogMajor {
  school_id: number;
  special_name: string | null;
  level2_name: string | null;
  level3_name: string | null;
  xueke_rank: string | null;
  xueke_rank_score: string | null;
  nation_feature: string | null;
  nation_first_class: string | null;
  ruanke_rank: string | null;
  ruanke_level: string | null;
  limit_year: string | null;
}

export interface QuickSearchScore {
  school_id: number;
  spname: string | null;
  year: number | null;
  min: number | null;
  min_section: number | null;
  sg_info: string | null;
  local_province_name: string | null;
  local_type_name: string | null;
}

export interface QuickSearchRule {
  policy_type: string;
  policy_name: string | null;
  rule_key: string | null;
  effective_year: number | null;
  confidence: number | null;
  major_name: string | null;
  quote: string;
  content: Record<string, unknown>;
}

export interface QuickSearchCollege {
  school_id: number;
  name: string | null;
  province_name: string | null;
  city_name: string | null;
  level_name: string | null;
  type_name: string | null;
  nature_name: string | null;
  f985: boolean | null;
  f211: boolean | null;
  dual_class_name: string | null;
  belong: string | null;
  a_subject: string | null;
  admissions: QuickSearchAdmission[];
  catalog_majors: QuickSearchCatalogMajor[];
  scores: QuickSearchScore[];
  rules: QuickSearchRule[];
}

export interface QuickSearchLatestScore {
  special_id: number;
  school_id: number;
  spname: string | null;
  year: number | null;
  min: number | null;
  min_section: number | null;
  local_province_name: string | null;
}

export interface QuickSearchMajorSchool {
  special_id: number;
  school_id: number;
  school_name: string | null;
  province_name: string | null;
  f985: boolean | null;
  f211: boolean | null;
  dual_class_name: string | null;
  xueke_rank: string | null;
  xueke_rank_score: string | null;
  nation_feature: string | null;
  nation_first_class: string | null;
  limit_year: string | null;
  latest_score: QuickSearchLatestScore | null;
}

export interface QuickSearchMajor {
  special_id: number;
  name: string | null;
  level2_name: string | null;
  level3_name: string | null;
  code: string | null;
  schools: QuickSearchMajorSchool[];
}

export interface QuickSearchResult {
  query: string;
  colleges: QuickSearchCollege[];
  majors: QuickSearchMajor[];
}

// ---- 分数/位次反查（冲稳保三档） ----

export type ReverseTag = "冲" | "稳" | "保";

export interface ReverseSearchItem {
  school_id: number;
  school_name: string | null;
  spname: string | null;
  year: number | null;
  min: number | null;
  min_section: number | null;
  sg_info: string | null;
  special_group: string | null;
  local_batch_name: string | null;
  zslx_name: string | null;
  college_province: string | null;
  city_name: string | null;
  nature_name: string | null;
  f985: boolean | null;
  f211: boolean | null;
  dual_class_name: string | null;
  tag: ReverseTag;
  diff?: number; // score 模式：专业最低分 - 考生分
  ratio?: number; // rank 模式：专业最低位次 / 考生位次
}

export interface ReverseSearchResult {
  mode: "score" | "rank";
  value: number;
  province_id: number;
  province_name: string | null;
  type_id: number | null;
  type_name: string | null;
  type_limited: boolean;
  year: number | null;
  max_year: number | null;
  total: number;
  counts: Record<ReverseTag, number>;
  items: ReverseSearchItem[];
  truncated: boolean;
  notes: string[];
}

// ---- 志愿填报助手（advisor P0）----
export interface AdvisorProvinceMode {
  province_id: number;
  province_name: string;
  mode: string; // 院校专业组 / 专业+院校 / 院校+专业
  volunteer_max: number;
  has_adjust: boolean;
}

export interface AdvisorTypeOption {
  type_id: number;
  type_name: string;
  level_id: number;
  batch_name: string | null;
  year: number;
}

export interface AdvisorTypeOptions {
  province_id: number;
  options: AdvisorTypeOption[];
}

export interface AdvisorBenchmark {
  tag: string; // 985 / 211 / 其他
  school_id: number;
  name: string | null;
  min_section: number | null;
  f985: boolean;
  f211: boolean;
  city_name: string | null;
  province_name: string | null;
  nature_name: string | null;
  dual_class_name: string | null;
}

export interface AdvisorEquivalent {
  year: number;
  score: number | string;
}

export interface AdvisorDiagnoseResult {
  province_id: number;
  province_name: string | null;
  type_id: number;
  type_name: string;
  level_id: number;
  score: number;
  year: number | null;
  batch_name: string | null;
  rank: number | null;
  max_total: number | null;
  percentile: number | null;
  beat_percent: number | null;
  equivalent: AdvisorEquivalent | null;
  benchmarks: AdvisorBenchmark[];
  notes: string[];
}

export interface AdvisorEvidencePoint {
  year: number;
  min_section: number;
}

export type AdvisorProbTag = "冲" | "稳" | "保";

export interface AdvisorRecommendItem {
  school_id: number;
  name: string | null;
  min_section: number | null;
  city_name: string | null;
  province_name: string | null;
  nature_name: string | null;
  f985: boolean;
  f211: boolean;
  dual_class_name: string | null;
  subject_a: boolean;
  probability: number | null;
  tag: AdvisorProbTag | null;
  flags: string[];
  evidence: AdvisorEvidencePoint[];
  subject_note: string | null;
}

export interface AdvisorExcludedItem {
  school_id: number;
  name: string | null;
  reasons: string[];
  rule_refs: Record<string, unknown>[];
}

export interface AdvisorRecommendResult {
  items: AdvisorRecommendItem[];
  total: number;
  page: number;
  page_size: number;
  type_limited: boolean;
  excluded: AdvisorExcludedItem[];
  excluded_total: number;
  notes: string[];
}

export interface AdvisorEvidenceResult {
  school_id: number;
  province_name?: string | null;
  years: AdvisorEvidencePoint[];
  flag: string | null;
}

export interface AdvisorPurityGroup {
  special_group: string;
  special_count: number;
  elite_count: number;
  cold_count: number;
  purity: number;
  risk: boolean;
  cold_names: string[];
  message: string | null;
}

export interface AdvisorPurityResult {
  school_id: number;
  province_name: string;
  year: number | null;
  school_name?: string | null;
  groups: AdvisorPurityGroup[];
  notes?: string[];
}

// 院校招生专业（majors 双源端点：score 分数线源优先，catalog 目录兜底）
export interface MajorOption {
  source: "score" | "catalog";
  // score 源：专业分数线（含位次/选科要求）
  spname?: string | null;
  special_group?: string | null;
  min_section?: number | null;
  sg_info?: string | null;
  sg_sxk?: string | null;
  // catalog 源：开设专业目录（含学制/特色/学科评估）
  special_name?: string | null;
  limit_year?: string | null;
  nation_feature?: string | null;
  nation_first_class?: string | null;
  xueke_rank_score?: string | null;
  level2_name?: string | null;
  level3_name?: string | null;
  code?: string | null;
  // 公共
  special_id?: number | null;
  year?: number | null;
}

export interface AdvisorMajorsResult {
  school_id: number;
  source: "score" | "catalog";
  year?: number | null;
  note?: string | null;
  items: MajorOption[];
  total: number;
}

export interface AdvisorProfile {
  id?: number;
  color_vision: string | null;
  height: string | null;
  foreign_language: string | null;
  english_score: number | null;
  math_score: number | null;
  tuition_limit: number | null;
  subject1: string | null;
  subject2: string | null;
  subject3: string | null;
  updated_at?: string | null;
}

export interface AdvisorProfileUpdate {
  color_vision?: string | null;
  height?: string | null;
  foreign_language?: string | null;
  english_score?: number | null;
  math_score?: number | null;
  tuition_limit?: number | null;
  subject1?: string | null;
  subject2?: string | null;
  subject3?: string | null;
}

export interface AdvisorVolunteerItem {
  id: number;
  plan_id: number;
  sort_order: number;
  school_id: number;
  school_name: string | null;
  code_enroll: string | null;
  special_group: string | null;
  major_names: string[] | null;
  adjust: boolean;
  probability: number | null;
  tag: AdvisorProbTag | null;
  min_section: number | null;
}

export interface AdvisorPlanListItem {
  id: number;
  name: string;
  province_id: number | null;
  province_name: string | null;
  type_id: number | null;
  score: number | null;
  rank: number | null;
  share_token: string | null;
  created_at: string;
  updated_at: string;
  item_count: number;
}

export interface AdvisorPlan {
  id: number;
  name: string;
  province_id: number | null;
  province_name: string | null;
  type_id: number | null;
  score: number | null;
  rank: number | null;
  share_token: string | null;
  created_at: string;
  updated_at: string;
  type_name?: string | null;
  items?: AdvisorVolunteerItem[];
}

export interface AdvisorPlanCreate {
  name: string;
  province_id?: number | null;
  province_name?: string | null;
  type_id?: number | null;
  score?: number | null;
  rank?: number | null;
}

export interface AdvisorItemAdd {
  school_id: number;
  special_group?: string | null;
  major_names?: string[] | null;
  adjust?: boolean;
  probability?: number | null;
  tag?: AdvisorProbTag | null;
  min_section?: number | null;
}

export interface AdvisorItemUpdate {
  adjust?: boolean;
  special_group?: string;
  major_names?: string[] | null;
  probability?: number;
  tag?: AdvisorProbTag;
  min_section?: number;
  move?: "up" | "down";
}

export interface AdvisorHealthCheck {
  level: "error" | "warning" | "info";
  code: string;
  message: string;
}

export interface AdvisorHealthResult {
  score: number | null;
  checks: AdvisorHealthCheck[];
  notes?: string[];
  mode?: string;
  volunteer_max?: number;
  has_adjust?: boolean;
  item_count?: number;
}

export interface AdvisorSharedPlan extends AdvisorPlan {
  type_name: string | null;
  items: AdvisorVolunteerItem[];
  health?: AdvisorHealthResult;
}

// ---- 招生政策（policy P1）----
export interface PolicySource {
  id: number;
  name: string;
  url: string | null;
  source_level: string; // A 官方 / B 官方平台 / C 资讯
  source_type: string; // national / provincial / university
  province_id: number | null;
  school_id: number | null;
  note: string | null;
}

export interface PolicyRule {
  id: number;
  school_id: number | null;
  province_id: number | null;
  policy_type: string;
  policy_name: string | null;
  effective_year: number | null;
  rule_key: string;
  rule_content: Record<string, unknown>; // 含 quote 原文引用
  source_document_id: number | null;
  confidence: number | null;
  review_status: number;
  created_at: string;
  updated_at: string;
}

export interface PolicyDocument {
  id: number;
  source_id: number | null;
  url: string;
  title: string;
  doc_type: string;
  school_id: number | null;
  news_type: string | null;
  effective_year: number | null;
  publish_date: string | null;
  file_hash: string;
  origin_page_id: number | null;
  fetched_at: string;
}

export interface PlanSimulateResult {
  matched_index: number | null;
  school: string | null;
  matched_min_section: number | null;
  unmatched: boolean;
  note: string | null;
  mode?: string;
  reference: boolean;
  rank: number;
  data_year: number | null;
}
