// 系统运维页（T6.13）：Worker 运行状态监控 + 运维操作（二次确认）+ 安全策略只读视图。
import {
  Badge,
  Button,
  Card,
  Col,
  Descriptions,
  InputNumber,
  Modal,
  Row,
  Space,
  Statistic,
  Tag,
  Typography,
  message,
} from "antd";
import { useEffect, useState } from "react";

import client from "../api/client";
import type {
  GcResponse,
  MaintenanceResult,
  SecurityPolicy,
  WorkerStatus,
} from "../api/types";

// ---- 运维结果展示 ----

function OpsResultTable({ result }: { result: MaintenanceResult | GcResponse | null }) {
  if (!result) return null;
  if ("action" in result) {
    return (
      <Typography.Paragraph style={{ marginTop: 12, marginBottom: 0 }}>
        <Tag color="blue">{result.action}</Tag>
        <Typography.Text>受影响数量：{result.affected_count}</Typography.Text>
      </Typography.Paragraph>
    );
  }
  return (
    <Space direction="vertical" style={{ width: "100%", marginTop: 12 }}>
      <Space wrap>
        <Tag color={result.orphan_count > 0 ? "orange" : "green"}>
          孤儿对象 {result.orphan_count}
        </Tag>
        <Tag color="blue">已引用 {result.referenced_count}</Tag>
        <Tag>总对象 {result.total_objects}</Tag>
        <Tag color={result.dry_run ? "default" : "red"}>
          {result.dry_run ? "预览（未删除）" : "已实际清理"}
        </Tag>
      </Space>
      <Typography.Text type="secondary">{result.message}</Typography.Text>
    </Space>
  );
}

// ---- 运维操作卡 ----

function MaintenanceCard({ onRefresh }: { onRefresh: () => void }) {
  const [recoverLoading, setRecoverLoading] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [gcLoading, setGcLoading] = useState(false);
  const [retentionHours, setRetentionHours] = useState(24);
  const [result, setResult] = useState<MaintenanceResult | GcResponse | null>(null);
  const [lastPreview, setLastPreview] = useState<GcResponse | null>(null);

  const handleRecoverZombies = () => {
    Modal.confirm({
      title: "确认回收僵尸解析任务？",
      content: "将 running 超 10 分钟的解析任务重置为 retry，由 ParseWorker 重新拾取。",
      okText: "确认回收",
      okButtonProps: { danger: true },
      cancelText: "取消",
      onOk: async () => {
        setRecoverLoading(true);
        try {
          const { data } = await client.post<MaintenanceResult>(
            "/api/v1/system/maintenance/recover-zombies",
          );
          setResult(data);
          message.success(data.message);
          onRefresh();
        } catch {
          // 错误提示由拦截器统一弹出
        } finally {
          setRecoverLoading(false);
        }
      },
    });
  };

  const handleGcPreview = async () => {
    setPreviewLoading(true);
    try {
      const { data } = await client.post<GcResponse>(
        "/api/v1/system/maintenance/gc-preview",
        { retention_hours: retentionHours },
      );
      setResult(data);
      setLastPreview(data);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleGcRun = () => {
    Modal.confirm({
      title: "确认执行 CAS 孤儿对象清理？",
      content: `将永久删除 ${lastPreview?.orphan_count ?? 0} 个无引用的孤儿对象（保留期 ${retentionHours}h），该操作不可撤销。`,
      okText: "确认清理",
      okButtonProps: { danger: true },
      cancelText: "取消",
      onOk: async () => {
        setGcLoading(true);
        try {
          const { data } = await client.post<GcResponse>(
            "/api/v1/system/maintenance/gc-run",
            { retention_hours: retentionHours },
          );
          setResult(data);
          setLastPreview(null);
          message.success(data.message);
          onRefresh();
        } catch {
          // 错误提示由拦截器统一弹出
        } finally {
          setGcLoading(false);
        }
      },
    });
  };

  return (
    <Card title="运维操作" extra={<Typography.Text type="secondary">危险操作需二次确认</Typography.Text>}>
      <Space wrap>
        <Button danger loading={recoverLoading} onClick={handleRecoverZombies}>
          回收僵尸解析任务
        </Button>
        <Space.Compact>
          <InputNumber
            min={0}
            max={720}
            value={retentionHours}
            onChange={(v) => setRetentionHours(v ?? 0)}
            placeholder="保留期(h)"
          />
          <Button loading={previewLoading} onClick={handleGcPreview}>
            孤儿对象扫描预览
          </Button>
          <Button
            danger
            type="primary"
            loading={gcLoading}
            disabled={lastPreview === null || lastPreview.orphan_count === 0}
            onClick={handleGcRun}
          >
            执行清理
          </Button>
        </Space.Compact>
      </Space>
      <OpsResultTable result={result} />
    </Card>
  );
}

// ---- 安全策略只读视图 ----

function formatBytes(n: number): string {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

function SecurityPolicyCard() {
  const [policy, setPolicy] = useState<SecurityPolicy | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      try {
        const { data } = await client.get<SecurityPolicy>(
          "/api/v1/system/security-policy",
        );
        setPolicy(data);
      } catch {
        // 错误提示由拦截器统一弹出
      } finally {
        setLoading(false);
      }
    };
    void load();
  }, []);

  const ipv4Networks = policy?.blocked_networks.filter((n) => !n.includes(":")) ?? [];
  const ipv6Networks = policy?.blocked_networks.filter((n) => n.includes(":")) ?? [];

  return (
    <Card title="当前生效的安全策略（只读）" loading={loading}>
      {policy && (
        <Space direction="vertical" size={16} style={{ width: "100%" }}>
          <Descriptions column={2} size="small" bordered>
            <Descriptions.Item label="协议白名单">
              {policy.allowed_schemes.join(", ")}
            </Descriptions.Item>
            <Descriptions.Item label="单页最大限制">
              {formatBytes(policy.download_maxsize)}
            </Descriptions.Item>
            <Descriptions.Item label="Robots 遵循">
              <Badge status={policy.robots_obey ? "success" : "warning"} text={policy.robots_obey ? "已启用" : "已禁用"} />
            </Descriptions.Item>
            <Descriptions.Item label="Playwright 上下文上限">
              {policy.playwright_max_contexts} 上下文 × {policy.playwright_max_pages_per_context} 页
            </Descriptions.Item>
            <Descriptions.Item label="Playwright 导航超时">
              {policy.playwright_navigation_timeout_ms} ms
            </Descriptions.Item>
            <Descriptions.Item label="SSRF 豁免主机">
              {policy.ssrf_allowed_hosts.length > 0 ? (
                <Tag color="orange">{policy.ssrf_allowed_hosts.join(", ")}</Tag>
              ) : (
                "无（默认拦截全部私网）"
              )}
            </Descriptions.Item>
          </Descriptions>
          <Row gutter={16}>
            <Col span={12}>
              <Typography.Text type="secondary">SSRF 拦截 IPv4 网段</Typography.Text>
              <div style={{ marginTop: 8 }}>
                {ipv4Networks.map((n) => (
                  <Tag key={n}>{n}</Tag>
                ))}
              </div>
            </Col>
            <Col span={12}>
              <Typography.Text type="secondary">SSRF 拦截 IPv6 网段</Typography.Text>
              <div style={{ marginTop: 8 }}>
                {ipv6Networks.map((n) => (
                  <Tag key={n}>{n}</Tag>
                ))}
              </div>
            </Col>
          </Row>
        </Space>
      )}
    </Card>
  );
}

// ---- 页面入口 ----

export default function SystemPage() {
  const [workers, setWorkers] = useState<WorkerStatus | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = async () => {
    try {
      const { data } = await client.get<WorkerStatus>("/api/v1/system/workers");
      setWorkers(data);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setLoading(true);
    void refresh();
    const timer = window.setInterval(() => void refresh(), 10_000);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Row gutter={16}>
        <Col span={12}>
          <Card title="CrawlDispatcher 调度器" loading={loading}>
            <Row gutter={16}>
              <Col span={8}>
                <Statistic
                  title="状态"
                  valueRender={() => (
                    <Badge
                      status={workers?.dispatcher_alive ? "success" : "error"}
                      text={workers?.dispatcher_alive ? "存活" : "失联"}
                    />
                  )}
                />
              </Col>
              <Col span={8}>
                <Statistic title="运行中任务" value={workers?.dispatcher_running_tasks ?? 0} />
              </Col>
              <Col span={8}>
                <Statistic
                  title="僵尸任务"
                  value={workers?.crawl_zombies ?? 0}
                  valueStyle={{ color: (workers?.crawl_zombies ?? 0) > 0 ? "#cf1322" : undefined }}
                />
              </Col>
            </Row>
          </Card>
        </Col>
        <Col span={12}>
          <Card title="ParseWorker 解析器" loading={loading}>
            <Row gutter={16}>
              <Col span={6}>
                <Statistic title="待解析" value={workers?.parse_pending ?? 0} />
              </Col>
              <Col span={6}>
                <Statistic title="重试中" value={workers?.parse_retry ?? 0} />
              </Col>
              <Col span={6}>
                <Statistic title="运行中" value={workers?.parse_running ?? 0} />
              </Col>
              <Col span={6}>
                <Statistic
                  title="僵尸任务"
                  value={workers?.parse_zombies ?? 0}
                  valueStyle={{ color: (workers?.parse_zombies ?? 0) > 0 ? "#cf1322" : undefined }}
                />
              </Col>
            </Row>
            <Typography.Paragraph style={{ marginTop: 12, marginBottom: 0 }} type="secondary">
              近 1 小时完成 {workers?.parse_completed_1h ?? 0} 条，速率 {workers?.parse_rate_per_min ?? 0} 条/分钟
            </Typography.Paragraph>
          </Card>
        </Col>
      </Row>
      <MaintenanceCard onRefresh={() => void refresh()} />
      <SecurityPolicyCard />
    </Space>
  );
}
