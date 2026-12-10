# =============================================================================
# 用户端 portal 镜像（多阶段构建）
#
# 阶段 1（builder）：Node 24 安装依赖并构建静态产物（vue-tsc + vite build）
# 阶段 2（runtime）：Nginx 静态托管 dist，并将 /api 反向代理至 SaaS 服务容器
# =============================================================================

# ---- 阶段 1：Node 构建 ----
FROM node:24-alpine AS builder

WORKDIR /app

# 先复制依赖清单与 npm 镜像配置（npmmirror），最大化利用 Docker 构建缓存
COPY package.json package-lock.json .npmrc ./
RUN npm ci --no-audit --no-fund

# 复制源码并构建（vue-tsc 类型检查 + vite 产物打包）
COPY . .
RUN npm run build

# ---- 阶段 2：Nginx 静态托管 + API 反代 ----
FROM nginx:1.27-alpine AS runtime

# 静态产物
COPY --from=builder /app/dist /usr/share/nginx/html
# 站点配置：SPA 路由回退 + /api 反向代理（详见 nginx.conf）
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80