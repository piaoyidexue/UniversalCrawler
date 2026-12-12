// 公开搜索 API 封装（/api/v1/pan/*，无鉴权；429 限流由后端令牌桶+日配额控制）。
import { message } from "antd";
import axios, { AxiosError } from "axios";

interface ApiErrorBody {
  code: string;
  message: string;
  detail?: unknown;
}

const client = axios.create({ baseURL: "", timeout: 30_000 });

client.interceptors.response.use(
  (resp) => resp,
  (error: AxiosError<ApiErrorBody>) => {
    const status = error.response?.status;
    if (status === 429) {
      message.warning(error.response?.data?.message ?? "请求过于频繁，请稍后再试");
    } else if (error.response?.data?.message) {
      message.error(error.response.data.message);
    } else if (error.code === "ECONNABORTED") {
      message.error("请求超时，请稍后重试");
    } else {
      message.error("网络异常，请稍后重试");
    }
    return Promise.reject(error);
  },
);

export interface PanSearchItem {
  id: number | null;
  title: string;
  platform: string;
  share_url: string;
  access_code: string | null;
  category: string;
  alive_status: string;
  publish_time: string | null;
  source_count: number;
  origin: "offline" | "realtime" | "both";
}

export interface PanSearchResult {
  items: PanSearchItem[];
  total: number;
  cached: boolean;
  realtime_used: boolean;
}

export interface PanResourceDetail extends Omit<PanSearchItem, "origin"> {
  sources: { channel_type: string; source_name: string }[];
}

export interface PanStats {
  total: number;
  alive: number;
  today_new: number;
  platforms: { platform: string; cnt: number }[];
}

export async function searchPan(params: {
  q: string;
  platform?: string;
  category?: string;
  limit?: number;
}): Promise<PanSearchResult> {
  const query: Record<string, unknown> = { q: params.q, limit: params.limit ?? 30 };
  if (params.platform) query.platform = params.platform;
  if (params.category) query.category = params.category;
  const resp = await client.get<PanSearchResult>("/api/v1/pan/search", { params: query });
  return resp.data;
}

export async function fetchPanDaily(limit = 50): Promise<PanSearchItem[]> {
  const resp = await client.get<{ items: PanSearchItem[] }>("/api/v1/pan/daily", {
    params: { limit },
  });
  return resp.data.items;
}

export async function fetchPanStats(): Promise<PanStats> {
  const resp = await client.get<PanStats>("/api/v1/pan/stats");
  return resp.data;
}

export async function fetchPanResource(id: number): Promise<PanResourceDetail> {
  const resp = await client.get<PanResourceDetail>(`/api/v1/pan/resource/${id}`);
  return resp.data;
}

export async function submitTakedown(payload: {
  url: string;
  reason: string;
  contact?: string;
}): Promise<{ id: number; status: string }> {
  const resp = await client.post<{ id: number; status: string }>("/api/v1/pan/takedown", payload);
  return resp.data;
}