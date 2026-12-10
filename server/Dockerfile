# =============================================================================
# SaaS 业务服务镜像（多阶段构建）
#
# 阶段 1（builder）：Maven + JDK 17 编译打包（阿里云镜像加速，见 settings.xml）
# 阶段 2（runtime）：JRE 17 精简运行镜像
#
# DDL 由 Python 侧 Alembic 单一所有权管理，JPA ddl-auto=validate 仅校验。
# =============================================================================

# ---- 阶段 1：Maven 构建 ----
FROM maven:3.9-eclipse-temurin-17 AS builder

WORKDIR /build

# 先复制依赖清单与镜像配置，最大化利用 Docker 构建缓存
COPY settings.xml pom.xml ./
RUN mvn -s settings.xml -B -q dependency:go-offline || true

# 复制源码并打包（跳过测试：mvn test 已在 CI/本地门禁执行）
COPY src ./src
RUN mvn -s settings.xml -B -DskipTests package

# ---- 阶段 2：JRE 运行 ----
FROM eclipse-temurin:17-jre AS runtime

WORKDIR /app

COPY --from=builder /build/target/saas-server-0.1.0.jar app.jar

EXPOSE 8082

ENTRYPOINT ["java", "-jar", "/app/app.jar"]