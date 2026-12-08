// 仪表盘总览页：核心指标卡片 + 7 日趋势/页面类型图表 + 活跃任务与 Worker 状态。
// 指标每 10 秒静默刷新（不打断用户操作）。
import { Line, Pie, type LineConfig, type PieConfig } from "@ant-design/charts";
import {
  Badge,
  Card,
  Col,
  Empty,
  Progress,
  Row,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
} from "antd";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import client from "../api/client";
import type { DashboardStats, TaskSummary, WorkerStatus } from "../api/types";

const REFRESH_INTERVAL_MS = 10_000;

const STATUS_COLORS: Record<string, string> = {
  pending: "default",
  running: "processing",
  paused: "warning",
  completed: "success",
  failed: "error",
  cancelled: "default",
};

const STATUS_LABELS: Record<string, string> = {
  pending: "待运行",
  running: "运行中",
  paused: "已暂停",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

export default function DashboardPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [workers, setWorkers] = useState<WorkerStatus | null>(null);
  const [runningTasks, setRunningTasks] = useState<TaskSummary[]>([]);

  const refresh = async () => {
    try {
      const [statsResp, workersResp, tasksResp] = await Promise.all([
        client.get<DashboardStats>("/api/v1/dashboard/stats"),
        client.get<WorkerStatus>("/api/v1/system/workers"),
        client.get<{ items: TaskSummary[] }>("/api/v1/tasks", {
          params: { status: "running", page_size: 100 },
        }),
      ]);
      setStats(statsResp.data);
      setWorkers(workersResp.data);
      setRunningTasks(tasksResp.data.items);
    } catch {
      // 刷新失败静默保留旧数据（错误提示由拦截器统一弹出）
    }
  };

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), REFRESH_INTERVAL_MS);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const runningCount =
    stats?.tasks.find((t) => t.status === "running")?.count ?? 0;

  const lineConfig: LineConfig = {
    data: (stats?.daily_trend ?? []).flatMap((d) => [
      { day: d.day.slice(5), value: d.pages, type: "采集页面" },
      { day: d.day.slice(5), value: d.contents, type: "解析内容" },
    ]),
    xField: "day",
    yField: "value",
    seriesField: "type",
    smooth: true,
    height: 300,
    color: ["#1677ff", "#52c41a"],
    legend: { position: "top" as const },
    point: { size: 3 },
  };

  const pieConfig: PieConfig = {
    data: (stats?.page_types ?? []).map((t) => ({ type: t.page_type, value: t.count })),
    angleField: "value",
    colorField: "type",
    height: 300,
    radius: 0.8,
    innerRadius: 0.55,
    label: { text: "value", position: "outside" as const },
    legend: { position: "bottom" as const },
    tooltip: { title: "type" },
  };

  const taskColumns = [
    {
      title: "任务名称",
      dataIndex: "task_name",
      render: (name: string, row: TaskSummary) => (
        <Link to={`/tasks/${row.id}`}>{name}</Link>
      ),
    },
    {
      title: "状态",
      dataIndex: "task_status",
      width: 100,
      render: (status: string) => (
        <Tag color={STATUS_COLORS[status]}>{STATUS_LABELS[status] ?? status}</Tag>
      ),
    },
    {
      title: "进度",
      dataIndex: "progress_percent",
      width: 220,
      render: (percent: number, row: TaskSummary) => (
        <Space>
          <Progress
            percent={percent}
            size="small"
            style={{ width: 140 }}
            showInfo={false}
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {row.crawled_urls}/{row.max_pages}
          </Typography.Text>
        </Space>
      ),
    },
  ];

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title="运行中任务" value={runningCount} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="累计采集网页" value={stats?.total_pages ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic
              title="CAS 内容去重率"
              value={stats ? Math.round(stats.cas.dedup_ratio * 10000) / 100 : 0}
              suffix="%"
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic
              title="待解析队列积压"
              value={stats?.parse_queue_backlog ?? 0}
              valueStyle={{
                color: (stats?.parse_queue_backlog ?? 0) > 0 ? "#faad14" : undefined,
              }}
            />
          </Card>
        </Col>
      </Row>

      <Row gutter={16}>
        <Col span={14}>
          <Card title="近 7 日采集 / 解析趋势">
            <Line {...lineConfig} />
          </Card>
        </Col>
        <Col span={10}>
          <Card title="页面类型分布">
            {(stats?.page_types ?? []).length > 0 ? (
              <Pie {...pieConfig} />
            ) : (
              <Empty description="暂无结构化内容" style={{ padding: "100px 0" }} />
            )}
          </Card>
        </Col>
      </Row>

      <Row gutter={16}>
        <Col span={14}>
          <Card title="活跃任务" extra={<Link to="/tasks">查看全部</Link>}>
            <Table<TaskSummary>
              rowKey="id"
              columns={taskColumns}
              dataSource={runningTasks}
              size="small"
              pagination={false}
              locale={{ emptyText: "当前没有运行中的任务" }}
            />
          </Card>
        </Col>
        <Col span={10}>
          <Card title="Worker 状态">
            <Space direction="vertical" size={12} style={{ width: "100%" }}>
              <Space>
                <Badge
                  status={workers?.dispatcher_alive ? "processing" : "error"}
                  text={
                    workers?.dispatcher_alive
                      ? "CrawlDispatcher 在线"
                      : "CrawlDispatcher 离线"
                  }
                />
                <Typography.Text type="secondary">
                  （分发任务 {workers?.dispatcher_running_tasks ?? 0} 个）
                </Typography.Text>
              </Space>
              <Space>
                <Badge
                  status={workers ? "processing" : "default"}
                  text={`ParseWorker 解析队列：待处理 ${workers?.parse_pending ?? 0} / 重试 ${
                    workers?.parse_retry ?? 0
                  } / 运行中 ${workers?.parse_running ?? 0}`}
                />
              </Space>
              <Typography.Text type="secondary">
                近 1 小时解析速率：{workers?.parse_rate_per_min ?? 0} 条/分钟
                {workers && workers.parse_zombies > 0 && (
                  <Typography.Text type="warning">
                    ，发现 {workers.parse_zombies} 个僵尸解析任务（可到系统运维页恢复）
                  </Typography.Text>
                )}
              </Typography.Text>
            </Space>
          </Card>
        </Col>
      </Row>
    </Space>
  );
}
