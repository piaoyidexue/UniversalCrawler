<template>
  <a-config-provider :locale="zhCN" :theme="{ token: { colorPrimary: '#2f54eb' } }">
    <router-view />
  </a-config-provider>
</template>

<script setup lang="ts">
import zhCN from 'ant-design-vue/es/locale/zh_CN'
</script>