$env:SAAS_DB_PASSWORD = "crawler_dev_password"
# 本地验证：容器 api 为旧镜像（无 internal 路由），指向本地 uvicorn:8000
$env:CRAWLER_API_BASE_URL = "http://localhost:8000"
java -jar D:\Self\UniversalCrawler\server\target\saas-server-0.1.0.jar