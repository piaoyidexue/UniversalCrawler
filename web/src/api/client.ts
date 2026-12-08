// 统一 HTTP Client：
// - 请求拦截：自动附加 JWT Token（localStorage 持久化）；
// - 响应拦截：401 清除登录态并跳转登录页；其余错误统一 antd message 提示；
// - 后端统一错误体见 crawler/api/schemas.py 的 ErrorResponse。
import { message } from "antd";
import axios, { AxiosError } from "axios";

export interface ApiErrorBody {
  code: string;
  message: string;
  detail?: unknown;
}

const TOKEN_KEY = "uc_admin_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

const client = axios.create({
  baseURL: "",
  timeout: 30_000,
});

client.interceptors.request.use((config) => {
  const token = getToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

let redirectingToLogin = false;

client.interceptors.response.use(
  (resp) => resp,
  (error: AxiosError<ApiErrorBody>) => {
    const status = error.response?.status;
    if (status === 401) {
      clearToken();
      // 登录页自身的 401（账密错误）不触发跳转
      if (!window.location.pathname.startsWith("/login") && !redirectingToLogin) {
        redirectingToLogin = true;
        message.error("登录已过期，请重新登录");
        window.location.href = "/login";
      }
    } else if (error.response?.data?.message) {
      message.error(error.response.data.message);
    } else if (error.code === "ECONNABORTED") {
      message.error("请求超时，请稍后重试");
    } else {
      message.error("网络异常，请检查后台服务是否可用");
    }
    return Promise.reject(error);
  },
);

export default client;
