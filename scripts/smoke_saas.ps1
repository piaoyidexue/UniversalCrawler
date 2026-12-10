# M5 SaaS 服务冒烟：登录→me→企业库→驾驶舱→配额→活动 CRUD→预警规则→通知→线索列表
# 用法：powershell -File scripts/smoke_saas.ps1 [-BaseUrl http://localhost:8082]
param([string]$BaseUrl = "http://localhost:8082")

$ErrorActionPreference = "Stop"

function PostJson($uri, $obj, $headers) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes(($obj | ConvertTo-Json -Depth 10))
    Invoke-RestMethod -Method Post -Uri $uri -ContentType "application/json; charset=utf-8" -Body $bytes -Headers $headers
}
function PutJson($uri, $obj, $headers) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes(($obj | ConvertTo-Json -Depth 10))
    Invoke-RestMethod -Method Put -Uri $uri -ContentType "application/json; charset=utf-8" -Body $bytes -Headers $headers
}

# 注册或登录（幂等：用户不存在时先注册 it_smoke_user）
try {
    $login = PostJson "$BaseUrl/api/v1/auth/login" @{username = "it_smoke_user"; password = "smoke_pass_123" } @{}
} catch {
    if ($_.Exception.Response.StatusCode.value__ -ne 401) { throw }
    $login = PostJson "$BaseUrl/api/v1/auth/register" @{
        tenant_name  = "it_smoke_tenant"
        username     = "it_smoke_user"
        password     = "smoke_pass_123"
        display_name = "Smoke User"
    } @{}
    Write-Host "OK register tenant=$($login.tenant.id)"
}
if (-not $login.access_token) { throw "登录失败" }
$h = @{Authorization = "Bearer $($login.access_token)" }
Write-Host "OK login user=$($login.user.username) tenant=$($login.tenant.id)"

$me = Invoke-RestMethod -Uri "$BaseUrl/api/v1/auth/me" -Headers $h
if ($me.user.role -ne "OWNER") { throw "me 角色错误" }
Write-Host "OK me role=$($me.user.role)"

$c = Invoke-RestMethod -Uri "$BaseUrl/api/v1/companies?page=1&size=3" -Headers $h
Write-Host "OK companies total=$($c.total) items=$($c.items.Count)"
if ($c.total -lt 1) { throw "企业库为空（预期有 M3 试采数据）" }
$detail = Invoke-RestMethod -Uri "$BaseUrl/api/v1/companies/$($c.items[0].id)" -Headers $h
Write-Host "OK company detail signals=$($detail.signals.Count) sources=$($detail.sources.Count)"

$sig = Invoke-RestMethod -Uri "$BaseUrl/api/v1/signals?page=1&size=5&tier=direct" -Headers $h
Write-Host "OK signals total=$($sig.total)"

$d = Invoke-RestMethod -Uri "$BaseUrl/api/v1/dashboard" -Headers $h
Write-Host "OK dashboard company_total=$($d.company_total) industries=$($d.industry_distribution.Count)"

$s = Invoke-RestMethod -Uri "$BaseUrl/api/v1/subscription" -Headers $h
if ($s.monthly_quota -ne 100) { throw "FREE 配额应为 100" }
Write-Host "OK subscription plan=$($s.plan) quota=$($s.monthly_quota) used=$($s.used)"

# 活动 CRUD
$camp = PostJson "$BaseUrl/api/v1/campaigns" @{
    campaign_name       = "it_smoke_campaign"
    product_description = "数控切割设备"
    target_industries   = @("C34")
    target_regions      = @("辽宁省")
    customer_profile    = @{keywords = @("数控", "切割") }
} $h
Write-Host "OK campaign create id=$($camp.id) match_status=$($camp.match_status)"
$upd = PutJson "$BaseUrl/api/v1/campaigns/$($camp.id)" @{campaign_name = "it_smoke_campaign_v2"; product_description = "激光切割设备" } $h
if ($upd.campaign_name -ne "it_smoke_campaign_v2") { throw "活动更新失败" }
Write-Host "OK campaign update name=$($upd.campaign_name)"

# 非法权重 422
try {
    PostJson "$BaseUrl/api/v1/campaigns" @{campaign_name = "it_bad_weights"; scoring_config = @{weights = @{fit = 50; intent = 40; freshness = 5; quality = 0 } } } $h | Out-Null
    throw "非法权重未被拒绝"
} catch {
    if ($_.Exception.Response.StatusCode.value__ -ne 422) { throw "权重校验应 422，实际 $($_.Exception.Response.StatusCode.value__)" }
    Write-Host "OK invalid weights -> 422"
}

# 预警规则 + 通知中心
$rule = PostJson "$BaseUrl/api/v1/alerts" @{
    rule_name    = "it_smoke_rule"
    rule_type    = "region"
    match_value  = @{provinces = @("辽宁省") }
    signal_types = @("PROCUREMENT", "BIDDING")
    notify_mode  = "realtime"
} $h
Write-Host "OK alert create id=$($rule.id)"
$unread = Invoke-RestMethod -Uri "$BaseUrl/api/v1/notifications/unread-count" -Headers $h
Write-Host "OK notifications unread=$($unread.unread)"
$notes = Invoke-RestMethod -Uri "$BaseUrl/api/v1/notifications?page=1&size=5" -Headers $h
Write-Host "OK notifications list total=$($notes.total)"

# 线索列表 + 导出（新租户应为空但接口 200）
$leads = Invoke-RestMethod -Uri "$BaseUrl/api/v1/leads?page=1&size=5" -Headers $h
Write-Host "OK leads total=$($leads.total)"
$xlsx = Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl/api/v1/leads/export" -Headers $h
if ($xlsx.Headers["Content-Type"] -notlike "*spreadsheetml*") { throw "导出类型错误" }
Write-Host "OK leads export bytes=$($xlsx.Content.Length)"

# 清理：删规则、删活动
Invoke-RestMethod -Method Delete -Uri "$BaseUrl/api/v1/alerts/$($rule.id)" -Headers $h | Out-Null
Invoke-RestMethod -Method Delete -Uri "$BaseUrl/api/v1/campaigns/$($camp.id)" -Headers $h | Out-Null
Write-Host "OK cleanup rule/campaign deleted"

Write-Host "SMOKE PASS"