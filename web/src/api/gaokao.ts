// 志愿填报数据 API client：同步控制与业务数据浏览。
import client from "./client";
import type {
  GaokaoCollege,
  GaokaoCollegeSpecial,
  GaokaoOverview,
  GaokaoScoreProvince,
  GaokaoScoreSection,
  GaokaoScoreSpecial,
  GaokaoSpecial,
  GaokaoSyncConfig,
  GaokaoSyncJob,
  PageResponse,
  QuickSearchResult,
  ReverseSearchResult,
} from "./types";

// ---- 同步控制 ----

export async function fetchGaokaoOverview(): Promise<GaokaoOverview> {
  const resp = await client.get<GaokaoOverview>("/api/v1/gaokao/overview");
  return resp.data;
}

export async function triggerGaokaoSync(): Promise<{ message: string }> {
  const resp = await client.post<{ message: string }>("/api/v1/gaokao/sync");
  return resp.data;
}

export async function fetchGaokaoSyncJobs(
  page = 1,
  pageSize = 20,
): Promise<PageResponse<GaokaoSyncJob>> {
  const resp = await client.get<PageResponse<GaokaoSyncJob>>("/api/v1/gaokao/sync-jobs", {
    params: { page, page_size: pageSize },
  });
  return resp.data;
}

export async function fetchGaokaoSyncConfig(): Promise<GaokaoSyncConfig> {
  const resp = await client.get<GaokaoSyncConfig>("/api/v1/gaokao/sync-config");
  return resp.data;
}

export async function updateGaokaoSyncConfig(
  enabled: boolean,
  intervalHours: number,
): Promise<GaokaoSyncConfig> {
  const resp = await client.put<GaokaoSyncConfig>("/api/v1/gaokao/sync-config", {
    enabled,
    interval_hours: intervalHours,
  });
  return resp.data;
}

// ---- 业务数据浏览 ----

export interface GaokaoListParams {
  page?: number;
  page_size?: number;
  keyword?: string;
}

export async function fetchGaokaoColleges(
  params: GaokaoListParams & { province?: string },
): Promise<PageResponse<GaokaoCollege>> {
  const resp = await client.get<PageResponse<GaokaoCollege>>("/api/v1/gaokao/colleges", {
    params,
  });
  return resp.data;
}

export async function fetchGaokaoSpecials(
  params: GaokaoListParams,
): Promise<PageResponse<GaokaoSpecial>> {
  const resp = await client.get<PageResponse<GaokaoSpecial>>("/api/v1/gaokao/specials", {
    params,
  });
  return resp.data;
}

export async function fetchGaokaoCollegeSpecials(
  params: GaokaoListParams & { school_id?: number },
): Promise<PageResponse<GaokaoCollegeSpecial>> {
  const resp = await client.get<PageResponse<GaokaoCollegeSpecial>>(
    "/api/v1/gaokao/college-specials",
    { params },
  );
  return resp.data;
}

export async function fetchGaokaoScoreSpecials(
  params: GaokaoListParams & { province?: string; year?: number },
): Promise<PageResponse<GaokaoScoreSpecial>> {
  const resp = await client.get<PageResponse<GaokaoScoreSpecial>>(
    "/api/v1/gaokao/score-specials",
    { params },
  );
  return resp.data;
}

export async function fetchGaokaoScoreProvinces(
  params: GaokaoListParams & { province?: string; year?: number },
): Promise<PageResponse<GaokaoScoreProvince>> {
  const resp = await client.get<PageResponse<GaokaoScoreProvince>>(
    "/api/v1/gaokao/score-provinces",
    { params },
  );
  return resp.data;
}

export async function fetchGaokaoScoreSections(
  params: GaokaoListParams & {
    province_id?: number;
    year?: number;
    type_id?: number;
    level_id?: number;
  },
): Promise<PageResponse<GaokaoScoreSection>> {
  const resp = await client.get<PageResponse<GaokaoScoreSection>>(
    "/api/v1/gaokao/score-sections",
    { params },
  );
  return resp.data;
}

// ---- 快速查找 ----

export async function fetchQuickSearch(q: string): Promise<QuickSearchResult> {
  const resp = await client.get<QuickSearchResult>("/api/v1/gaokao/quick-search", {
    params: { q },
  });
  return resp.data;
}

// ---- 分数/位次反查 ----

export interface ReverseSearchParams {
  mode: "score" | "rank";
  value: number;
  province_id: number;
  type_id?: number;
  year?: number;
}

export async function fetchReverseSearch(
  params: ReverseSearchParams,
): Promise<ReverseSearchResult> {
  const resp = await client.get<ReverseSearchResult>("/api/v1/gaokao/reverse-search", {
    params,
  });
  return resp.data;
}
