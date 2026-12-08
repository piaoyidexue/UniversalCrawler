// 志愿填报助手 API client：诊断 / 推荐 / 证据链 / 组纯度 / 防雷档案 / 方案 / 分享。
import client from "./client";
import type {
  AdvisorDiagnoseResult,
  AdvisorEvidenceResult,
  AdvisorHealthResult,
  AdvisorItemAdd,
  AdvisorItemUpdate,
  AdvisorMajorsResult,
  AdvisorPlan,
  AdvisorPlanCreate,
  AdvisorPlanListItem,
  AdvisorProfile,
  AdvisorProfileUpdate,
  AdvisorProvinceMode,
  AdvisorPurityResult,
  AdvisorRecommendResult,
  AdvisorSharedPlan,
  AdvisorTypeOptions,
  PageResponse,
  PlanSimulateResult,
  PolicyDocument,
  PolicyRule,
  PolicySource,
} from "./types";

// ---- 元数据 ----

export async function fetchAdvisorProvinceModes(): Promise<AdvisorProvinceMode[]> {
  const resp = await client.get<AdvisorProvinceMode[]>("/api/v1/advisor/meta/province-modes");
  return resp.data;
}

export async function fetchAdvisorTypeOptions(provinceId: number): Promise<AdvisorTypeOptions> {
  const resp = await client.get<AdvisorTypeOptions>("/api/v1/advisor/meta/type-options", {
    params: { province_id: provinceId },
  });
  return resp.data;
}

// ---- 诊断与推荐 ----

export async function diagnoseScore(body: {
  province_id: number;
  type_id: number;
  level_id: number;
  score: number;
  batch_name?: string | null;
}): Promise<AdvisorDiagnoseResult> {
  const resp = await client.post<AdvisorDiagnoseResult>("/api/v1/advisor/diagnose", body);
  return resp.data;
}

export async function fetchRecommendations(params: {
  province_id: number;
  type_id: number;
  rank: number;
  tags?: string[];
  keyword?: string;
  page?: number;
  page_size?: number;
}): Promise<AdvisorRecommendResult> {
  const query: Record<string, unknown> = {
    province_id: params.province_id,
    type_id: params.type_id,
    rank: params.rank,
    page: params.page ?? 1,
    page_size: params.page_size ?? 20,
  };
  if (params.tags && params.tags.length > 0) {
    query.tags = params.tags.join(",");
  }
  if (params.keyword) {
    query.keyword = params.keyword;
  }
  const resp = await client.get<AdvisorRecommendResult>("/api/v1/advisor/recommend", {
    params: query,
  });
  return resp.data;
}

export async function fetchCollegeEvidence(
  schoolId: number,
  provinceId: number,
  typeId: number,
): Promise<AdvisorEvidenceResult> {
  const resp = await client.get<AdvisorEvidenceResult>(
    `/api/v1/advisor/colleges/${schoolId}/evidence`,
    { params: { province_id: provinceId, type_id: typeId } },
  );
  return resp.data;
}

export async function fetchGroupPurity(
  schoolId: number,
  provinceId: number,
  year?: number,
): Promise<AdvisorPurityResult> {
  const resp = await client.get<AdvisorPurityResult>(
    `/api/v1/advisor/colleges/${schoolId}/group-purity`,
    { params: { province_id: provinceId, ...(year ? { year } : {}) } },
  );
  return resp.data;
}

export async function fetchSchoolMajors(
  schoolId: number,
  provinceId: number,
  typeId: number,
  year?: number,
): Promise<AdvisorMajorsResult> {
  const resp = await client.get<AdvisorMajorsResult>(
    `/api/v1/advisor/colleges/${schoolId}/majors`,
    { params: { province_id: provinceId, type_id: typeId, ...(year ? { year } : {}) } },
  );
  return resp.data;
}

// ---- 防雷档案 ----

export async function fetchAdvisorProfile(): Promise<AdvisorProfile> {
  const resp = await client.get<AdvisorProfile>("/api/v1/advisor/profile");
  return resp.data;
}

export async function updateAdvisorProfile(
  body: AdvisorProfileUpdate,
): Promise<AdvisorProfile> {
  const resp = await client.put<AdvisorProfile>("/api/v1/advisor/profile", body);
  return resp.data;
}

// ---- 方案管理 ----

export async function fetchPlans(): Promise<AdvisorPlanListItem[]> {
  const resp = await client.get<AdvisorPlanListItem[]>("/api/v1/advisor/plans");
  return resp.data;
}

export async function createPlan(body: AdvisorPlanCreate): Promise<AdvisorPlan> {
  const resp = await client.post<AdvisorPlan>("/api/v1/advisor/plans", body);
  return resp.data;
}

export async function fetchPlan(planId: number): Promise<AdvisorPlan> {
  const resp = await client.get<AdvisorPlan>(`/api/v1/advisor/plans/${planId}`);
  return resp.data;
}

export async function updatePlan(
  planId: number,
  body: Partial<AdvisorPlanCreate>,
): Promise<AdvisorPlan> {
  const resp = await client.put<AdvisorPlan>(`/api/v1/advisor/plans/${planId}`, body);
  return resp.data;
}

export async function deletePlan(planId: number): Promise<void> {
  await client.delete(`/api/v1/advisor/plans/${planId}`);
}

export async function addPlanItems(
  planId: number,
  items: AdvisorItemAdd[],
): Promise<AdvisorPlan["items"]> {
  const resp = await client.post<AdvisorPlan["items"]>(`/api/v1/advisor/plans/${planId}/items`, {
    items,
  });
  return resp.data;
}

export async function updatePlanItem(
  planId: number,
  itemId: number,
  body: AdvisorItemUpdate,
): Promise<AdvisorPlan["items"]> {
  const resp = await client.put<AdvisorPlan["items"]>(
    `/api/v1/advisor/plans/${planId}/items/${itemId}`,
    body,
  );
  return resp.data;
}

export async function deletePlanItem(planId: number, itemId: number): Promise<void> {
  await client.delete(`/api/v1/advisor/plans/${planId}/items/${itemId}`);
}

export async function sortPlan(planId: number): Promise<AdvisorPlan> {
  const resp = await client.post<AdvisorPlan>(`/api/v1/advisor/plans/${planId}/sort`);
  return resp.data;
}

export async function fetchPlanHealth(planId: number): Promise<AdvisorHealthResult> {
  const resp = await client.get<AdvisorHealthResult>(`/api/v1/advisor/plans/${planId}/health`);
  return resp.data;
}

export async function fetchPlanSimulate(planId: number): Promise<PlanSimulateResult> {
  const resp = await client.get<PlanSimulateResult>(`/api/v1/advisor/plans/${planId}/simulate`);
  return resp.data;
}

export async function createPlanShare(planId: number): Promise<{ token: string; url: string }> {
  const resp = await client.post<{ token: string; url: string }>(
    `/api/v1/advisor/plans/${planId}/share`,
  );
  return resp.data;
}

export async function fetchSharedPlan(token: string): Promise<AdvisorSharedPlan> {
  const resp = await client.get<AdvisorSharedPlan>(`/api/v1/advisor/share/plan/${token}`);
  return resp.data;
}

// ---- 招生政策（policy P1）----

export async function fetchPolicySources(): Promise<PolicySource[]> {
  const resp = await client.get<PolicySource[]>("/api/v1/advisor/policy/sources");
  return resp.data;
}

export async function fetchPolicyRules(params: {
  school_id?: number;
  province_id?: number;
  policy_type?: string;
  year?: number;
  page?: number;
  page_size?: number;
}): Promise<PageResponse<PolicyRule>> {
  const query: Record<string, unknown> = { page: params.page ?? 1, page_size: params.page_size ?? 20 };
  if (params.school_id !== undefined) query.school_id = params.school_id;
  if (params.province_id !== undefined) query.province_id = params.province_id;
  if (params.policy_type) query.policy_type = params.policy_type;
  if (params.year !== undefined) query.year = params.year;
  const resp = await client.get<PageResponse<PolicyRule>>("/api/v1/advisor/policy/rules", {
    params: query,
  });
  return resp.data;
}

export async function fetchPolicyDocuments(params: {
  school_id?: number;
  news_type?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
}): Promise<PageResponse<PolicyDocument>> {
  const query: Record<string, unknown> = { page: params.page ?? 1, page_size: params.page_size ?? 20 };
  if (params.school_id !== undefined) query.school_id = params.school_id;
  if (params.news_type) query.news_type = params.news_type;
  if (params.keyword) query.keyword = params.keyword;
  const resp = await client.get<PageResponse<PolicyDocument>>("/api/v1/advisor/policy/documents", {
    params: query,
  });
  return resp.data;
}

export async function triggerPolicySync(): Promise<{ message: string }> {
  const resp = await client.post<{ message: string }>("/api/v1/advisor/policy/sync");
  return resp.data;
}

// ---- 导出（xlsx 下载）----

function parseFilename(disposition: string | undefined, fallback: string): string {
  if (!disposition) {
    return fallback;
  }
  // Content-Disposition: attachment; filename*=UTF-8''%E5%BF%97...
  const match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (match) {
    try {
      return decodeURIComponent(match[1]);
    } catch {
      return fallback;
    }
  }
  const plain = disposition.match(/filename="?([^";]+)"?/i);
  return plain ? plain[1] : fallback;
}

export async function downloadPlanXlsx(planId: number): Promise<void> {
  const resp = await client.get(`/api/v1/advisor/plans/${planId}/export`, {
    responseType: "blob",
  });
  const filename = parseFilename(
    resp.headers["content-disposition"] as string | undefined,
    `志愿表_${planId}.xlsx`,
  );
  const url = URL.createObjectURL(resp.data as Blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
