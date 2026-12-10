import { defineStore } from 'pinia'
import { apiLogin, apiMe, apiRegister } from '@/api'
import { getToken, setToken } from '@/api/http'
import type { TenantInfo, UserInfo } from '@/api/types'

const USER_KEY = 'portal_user'
const TENANT_KEY = 'portal_tenant'

function readJson<T>(key: string): T | null {
  const raw = localStorage.getItem(key)
  if (!raw) return null
  try {
    return JSON.parse(raw) as T
  } catch {
    return null
  }
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: getToken() as string | null,
    user: readJson<UserInfo>(USER_KEY),
    tenant: readJson<TenantInfo>(TENANT_KEY),
  }),
  getters: {
    isLoggedIn: (s) => !!s.token,
    displayName: (s) => s.user?.display_name || s.user?.username || '',
  },
  actions: {
    applyAuth(data: { access_token: string; user: UserInfo; tenant: TenantInfo }) {
      this.token = data.access_token
      this.user = data.user
      this.tenant = data.tenant
      setToken(data.access_token)
      localStorage.setItem(USER_KEY, JSON.stringify(data.user))
      localStorage.setItem(TENANT_KEY, JSON.stringify(data.tenant))
    },
    async login(username: string, password: string) {
      this.applyAuth(await apiLogin(username, password))
    },
    async register(payload: {
      tenant_name: string
      username: string
      password: string
      display_name?: string
    }) {
      this.applyAuth(await apiRegister(payload))
    },
    async refreshMe() {
      const me = await apiMe()
      this.user = me.user
      this.tenant = me.tenant
      localStorage.setItem(USER_KEY, JSON.stringify(me.user))
      localStorage.setItem(TENANT_KEY, JSON.stringify(me.tenant))
    },
    logout() {
      this.token = null
      this.user = null
      this.tenant = null
      setToken(null)
      localStorage.removeItem(USER_KEY)
      localStorage.removeItem(TENANT_KEY)
    },
  },
})