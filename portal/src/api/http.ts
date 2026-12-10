import axios from 'axios'
import { message } from 'ant-design-vue'

// 统一 axios 实例：/api/v1 前缀 + Bearer 注入 + 401 跳登录
export const http = axios.create({ baseURL: '/api/v1', timeout: 30000 })

const TOKEN_KEY = 'portal_token'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

http.interceptors.request.use((config) => {
  const token = getToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

http.interceptors.response.use(
  (resp) => resp,
  (error) => {
    const status = error.response?.status
    const detail: string = error.response?.data?.detail || error.message || '请求失败'
    if (status === 401) {
      setToken(null)
      if (!location.hash.startsWith('#/login')) {
        location.hash = '#/login'
      }
    } else if (status !== 409 && status !== 402 && status !== 422) {
      // 409/402/422 由调用方按业务语义提示
      message.error(detail)
    }
    return Promise.reject(error)
  },
)

/** 提取后端 {"detail": ...} 错误文案 */
export function errDetail(error: unknown, fallback = '操作失败'): string {
  const e = error as { response?: { data?: { detail?: string } } }
  return e?.response?.data?.detail || fallback
}