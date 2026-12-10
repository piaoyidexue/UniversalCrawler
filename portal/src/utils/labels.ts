// 业务字典与展示工具（与 Python 情报引擎枚举对齐）

export const SIGNAL_TYPES: { value: string; label: string; color: string }[] = [
  { value: 'PROCUREMENT', label: '采购需求', color: 'red' },
  { value: 'BIDDING', label: '招标投标', color: 'volcano' },
  { value: 'RECRUITMENT_GROWTH', label: '招聘扩张', color: 'orange' },
  { value: 'COMPANY_EXPANSION', label: '企业扩张', color: 'gold' },
  { value: 'NEW_PROJECT', label: '新项目', color: 'lime' },
  { value: 'FINANCING', label: '融资', color: 'green' },
  { value: 'NEW_PRODUCT', label: '新产品', color: 'cyan' },
  { value: 'TECHNOLOGY_UPGRADE', label: '技术升级', color: 'blue' },
  { value: 'POLICY_OPPORTUNITY', label: '政策机遇', color: 'geekblue' },
  { value: 'BUSINESS_RISK', label: '经营风险', color: 'magenta' },
]

export const SIGNAL_TIERS: { value: string; label: string; color: string }[] = [
  { value: 'direct', label: '直接证据', color: 'red' },
  { value: 'indirect', label: '间接证据', color: 'orange' },
  { value: 'weak', label: '弱信号', color: 'default' },
]

export const LEAD_LEVELS: { value: string; label: string; color: string }[] = [
  { value: 'A', label: 'A 级（≥85）', color: 'red' },
  { value: 'B', label: 'B 级（≥70）', color: 'orange' },
  { value: 'C', label: 'C 级（≥50）', color: 'blue' },
  { value: 'D', label: 'D 级（<50）', color: 'default' },
]

export const LEAD_STATUSES: { value: string; label: string; color: string }[] = [
  { value: 'NEW', label: '新线索', color: 'blue' },
  { value: 'CONTACTED', label: '已联系', color: 'processing' },
  { value: 'QUALIFIED', label: '已确认', color: 'success' },
  { value: 'DISQUALIFIED', label: '已排除', color: 'default' },
]

export const MATCH_STATUSES: Record<string, { label: string; color: string }> = {
  idle: { label: '未匹配', color: 'default' },
  queued: { label: '排队中', color: 'processing' },
  running: { label: '匹配中', color: 'processing' },
  completed: { label: '已完成', color: 'success' },
  failed: { label: '失败', color: 'error' },
}

export const RULE_TYPES: { value: string; label: string }[] = [
  { value: 'company', label: '指定企业' },
  { value: 'industry', label: '行业' },
  { value: 'region', label: '地区' },
  { value: 'keyword', label: '关键词' },
  { value: 'signal_type', label: '信号类型' },
]

export const NOTIFY_MODES: { value: string; label: string }[] = [
  { value: 'realtime', label: '实时' },
  { value: 'daily', label: '每日摘要' },
  { value: 'weekly', label: '每周摘要' },
]

export const INDUSTRY_OPTIONS: { value: string; label: string }[] = [
  { value: 'C34', label: 'C34 通用设备制造业' },
  { value: 'C35', label: 'C35 专用设备制造业' },
  { value: 'C36', label: 'C36 汽车制造业' },
  { value: 'C38', label: 'C38 电气机械和器材制造业' },
  { value: 'C39', label: 'C39 计算机通信和其他电子设备制造业' },
  { value: 'C40', label: 'C40 仪器仪表制造业' },
  { value: 'C33', label: 'C33 金属制品业' },
  { value: 'C31', label: 'C31 黑色金属冶炼和压延加工业' },
  { value: 'C32', label: 'C32 有色金属冶炼和压延加工业' },
  { value: 'C26', label: 'C26 化学原料和化学制品制造业' },
  { value: 'C27', label: 'C27 医药制造业' },
  { value: 'C29', label: 'C29 橡胶和塑料制品业' },
  { value: 'C30', label: 'C30 非金属矿物制品业' },
  { value: 'C13', label: 'C13 农副食品加工业' },
  { value: 'C17', label: 'C17 纺织业' },
  { value: 'C21', label: 'C21 家具制造业' },
  { value: 'C22', label: 'C22 造纸和纸制品业' },
  { value: 'C23', label: 'C23 印刷和记录媒介复制业' },
  { value: 'C24', label: 'C24 文教工美体育和娱乐用品制造业' },
  { value: 'C25', label: 'C25 石油煤炭及其他燃料加工业' },
  { value: 'I65', label: 'I65 软件和信息技术服务业' },
  { value: 'I64', label: 'I64 互联网和相关服务' },
  { value: 'I63', label: 'I63 电信广播电视和卫星传输服务' },
]

export const PROVINCE_OPTIONS = [
  '北京市', '天津市', '河北省', '山西省', '内蒙古自治区', '辽宁省', '吉林省', '黑龙江省',
  '上海市', '江苏省', '浙江省', '安徽省', '福建省', '江西省', '山东省', '河南省',
  '湖北省', '湖南省', '广东省', '广西壮族自治区', '海南省', '重庆市', '四川省', '贵州省',
  '云南省', '西藏自治区', '陕西省', '甘肃省', '青海省', '宁夏回族自治区', '新疆维吾尔自治区',
].map((p) => ({ value: p, label: p }))

export const PLAN_LABELS: Record<string, string> = {
  FREE: '免费版',
  PRO: '专业版',
  ENTERPRISE: '企业版',
}

export function signalTypeLabel(v: string): string {
  return SIGNAL_TYPES.find((t) => t.value === v)?.label || v
}
export function signalTypeColor(v: string): string {
  return SIGNAL_TYPES.find((t) => t.value === v)?.color || 'default'
}
export function tierLabel(v: string): string {
  return SIGNAL_TIERS.find((t) => t.value === v)?.label || v
}
export function tierColor(v: string): string {
  return SIGNAL_TIERS.find((t) => t.value === v)?.color || 'default'
}
export function levelColor(v: string): string {
  return LEAD_LEVELS.find((t) => t.value === v)?.color || 'default'
}
export function statusLabel(v: string): string {
  return LEAD_STATUSES.find((t) => t.value === v)?.label || v
}
export function statusColor(v: string): string {
  return LEAD_STATUSES.find((t) => t.value === v)?.color || 'default'
}
export function industryLabel(code: string | null | undefined): string {
  if (!code) return '未知行业'
  return INDUSTRY_OPTIONS.find((t) => t.value === code)?.label || code
}

/** ISO 时间 → 本地 YYYY-MM-DD HH:mm */
export function fmtTime(v: string | null | undefined): string {
  if (!v) return '-'
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return v
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function fmtDate(v: string | null | undefined): string {
  if (!v) return '-'
  return v.slice(0, 10)
}

/** 注册资本（元）→ 万元展示 */
export function fmtCapital(v: number | null | undefined): string {
  if (v == null) return '-'
  if (v >= 100000000) return `${(v / 100000000).toFixed(2)} 亿元`
  if (v >= 10000) return `${(v / 10000).toFixed(1)} 万元`
  return `${v} 元`
}

/** 触发浏览器下载 Blob */
export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}