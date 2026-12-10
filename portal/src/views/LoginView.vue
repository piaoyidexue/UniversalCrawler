<template>
  <div class="login-bg">
    <div class="login-card">
      <div class="brand">
        <RadarChartOutlined style="font-size: 32px; color: #2f54eb" />
        <h1>企业情报线索平台</h1>
        <p class="muted">商业情报 · 采购意向 · AI 销售线索</p>
      </div>
      <a-tabs v-model:activeKey="tab" centered>
        <a-tab-pane key="login" tab="登录">
          <a-form layout="vertical" @finish="onLogin">
            <a-form-item label="用户名" name="username" :rules="[{ required: true, message: '请输入用户名' }]">
              <a-input v-model:value="loginForm.username" size="large" placeholder="用户名">
                <template #prefix><UserOutlined /></template>
              </a-input>
            </a-form-item>
            <a-form-item label="密码" name="password" :rules="[{ required: true, message: '请输入密码' }]">
              <a-input-password v-model:value="loginForm.password" size="large" placeholder="密码">
                <template #prefix><LockOutlined /></template>
              </a-input-password>
            </a-form-item>
            <a-button type="primary" html-type="submit" size="large" block :loading="loading">
              登录
            </a-button>
          </a-form>
        </a-tab-pane>
        <a-tab-pane key="register" tab="注册">
          <a-form layout="vertical" @finish="onRegister">
            <a-form-item label="企业/团队名称" name="tenant_name" :rules="[{ required: true, message: '请输入企业/团队名称' }]">
              <a-input v-model:value="regForm.tenant_name" size="large" placeholder="如：某某销售团队" />
            </a-form-item>
            <a-form-item label="用户名" name="reg_username" :rules="[{ required: true, min: 3, message: '至少 3 个字符' }]">
              <a-input v-model:value="regForm.username" size="large" placeholder="字母数字及 _@.-" />
            </a-form-item>
            <a-form-item label="显示名" name="display_name">
              <a-input v-model:value="regForm.display_name" size="large" placeholder="选填" />
            </a-form-item>
            <a-form-item label="密码" name="reg_password" :rules="[{ required: true, min: 8, message: '至少 8 个字符' }]">
              <a-input-password v-model:value="regForm.password" size="large" placeholder="至少 8 位" />
            </a-form-item>
            <a-button type="primary" html-type="submit" size="large" block :loading="loading">
              注册并开始（免费版）
            </a-button>
          </a-form>
        </a-tab-pane>
      </a-tabs>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { LockOutlined, RadarChartOutlined, UserOutlined } from '@ant-design/icons-vue'
import { errDetail } from '@/api/http'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()
const tab = ref('login')
const loading = ref(false)
const loginForm = reactive({ username: '', password: '' })
const regForm = reactive({ tenant_name: '', username: '', password: '', display_name: '' })

async function onLogin() {
  loading.value = true
  try {
    await auth.login(loginForm.username, loginForm.password)
    message.success('登录成功')
    router.push('/dashboard')
  } catch (e) {
    message.error(errDetail(e, '登录失败'))
  } finally {
    loading.value = false
  }
}

async function onRegister() {
  loading.value = true
  try {
    await auth.register({ ...regForm, display_name: regForm.display_name || undefined })
    message.success('注册成功，已开通免费版')
    router.push('/dashboard')
  } catch (e) {
    message.error(errDetail(e, '注册失败'))
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-bg {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, #1d39c4 0%, #2f54eb 45%, #597ef7 100%);
}
.login-card {
  width: 420px;
  background: #fff;
  border-radius: 12px;
  padding: 32px 36px 24px;
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.18);
}
.brand {
  text-align: center;
  margin-bottom: 12px;
}
.brand h1 {
  font-size: 20px;
  margin: 8px 0 4px;
}
</style>