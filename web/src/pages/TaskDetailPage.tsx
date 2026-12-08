// 任务详情页：概览卡片与控制按钮 + URL 队列 / 已抓取页面 / 实时日志终端三个 Tab。
import {
  ArrowLeftOutlined,
  PauseCircleOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  StopOutlined,
} from "@ant-design/icons";
import {
  Button,
  Card,
  Descriptions,
  message,
  Popconfirm,
  Progress,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import dayjs from "dayjs";
import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import client from "../api/client";
import type {
  PageResponse,
  PageSummary,
  TaskDetail,
  TaskErrorItem,
  UrlItem,
  UrlRetryResponse,
  UrlStatus,
} from "../api/types";
import LogTerminal from "../components/LogTerminal";

const TASK_REFRESH_MS = 10_000;

const URL_STATUS_COLORS: Record<string, string> = {
  pending: "default",
  running: "processing",
  completed: "success",
  failed: "error",
  skipped: "warning",
  ignored: "default",
};

const URL_STATUS_LABELS: Record<string, string> = {
  pending: "待抓取",
  running: "抓取中",
  completed: "已完成",
  failed: "失败",
  skipped: "已跳过",
  ignored: "已忽略",
};

const FETCH_LABELS: Record<string, string> = {
  scrapy_http: "HTTP",
  playwright: "Playwright",
};

const STAGE_LABELS: Record<string, string> = {
  dispatcher: "分发",
  crawl: "抓取",
  parse: "解析",
  schedule: "调度",
};

const STAGE_COLORS: Record<string, string> = {
  dispatcher: "volcano",
  crawl: "red",
  parse: "orange",
  schedule: "gold",
};

function StatusTag({ status }: { status: string }) {
  const colors: Record<string, string> = {
    pending: "default",
    running: "processing",
    paused: "warning",
    completed: "success",
    failed: "error",
    cancelled: "default",
  };
  const labels: Record<string, string> = {
    pending: "待运行",
    running: "运行中",
    paused: "已暂停",
    completed: "已完成",
    failed: "失败",
    cancelled: "已取消",
  };
  return <Tag color={colors[status]}>{labels[status] ?? status}</Tag>;
}

export default function TaskDetailPage() {
  const navigate = useNavigate();
  const { taskId } = useParams<{ taskId: string }>();
  const id = Number(taskId);
  const [task, setTask] = useState<TaskDetail | null>(null);

  const refresh = useCallback(async () => {
    try {
      const { data } = await client.get<TaskDetail>(`/api/v1/tasks/${id}`);
      setTask(data);
    } catch {
      // 错误提示由拦截器统一弹出
    }
  }, [id]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), TASK_REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const handleControl = async (action: string, tip: string) => {
    try {
      const { data } = await client.post<{ message: string }>(
        `/api/v1/tasks/${id}/${action}`,
      );
      message.success(data.message || tip);
      void refresh();
    } catch {
      // 错误提示由拦截器统一弹出
    }
  };

  if (!task) {
    return null;
  }

  const fetchTotal = task.fetch_stats.reduce((acc, s) => acc + s.count, 0);

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Card
        title={
          <Space>
            <Button
              icon={<ArrowLeftOutlined />}
              onClick={() => navigate("/tasks")}
            >
              返回
            </Button>
            <span>任务详情 #{task.id}</span>
            <StatusTag status={task.task_status} />
          </Space>
        }
        extra={
          <Space>
            {task.task_status === "running" && (
              <Button
                icon={<PauseCircleOutlined />}
                onClick={() => handleControl("pause", "暂停信号已发送")}
              >
                暂停
              </Button>
            )}
            {task.task_status === "paused" && (
              <Button
                icon={<PlayCircleOutlined />}
                onClick={() => handleControl("resume", "任务已恢复")}
              >
                恢复
              </Button>
            )}
            {["running", "pending", "paused"].includes(task.task_status) && (
              <Popconfirm
                title="确认取消该任务？"
                onConfirm={() => handleControl("cancel", "取消信号已发送")}
              >
                <Button danger icon={<StopOutlined />}>
                  取消
                </Button>
              </Popconfirm>
            )}
          </Space>
        }
      >
        <Descriptions
          column={4}
          size="small"
          items={[
            {
              key: "progress",
              label: "抓取进度",
              children: (
                <Space>
                  <Progress
                    percent={task.progress_percent}
                    size="small"
                    style={{ width: 160 }}
                  />
                  <Typography.Text type="secondary">
                    {task.crawled_urls}/{task.max_pages}
                  </Typography.Text>
                </Space>
              ),
            },
            {
              key: "failed",
              label: "失败 URL",
              children: (
                <Typography.Text
                  type={task.failed_urls > 0 ? "danger" : "secondary"}
                >
                  {task.failed_urls}
                </Typography.Text>
              ),
            },
            {
              key: "render",
              label: "渲染模式",
              children: <Tag>{task.render_mode}</Tag>,
            },
            {
              key: "scope",
              label: "采集范围",
              children: task.scope === "host" ? "仅当前主机" : "整个域名",
            },
            {
              key: "depth",
              label: "最大深度",
              children: `${task.max_depth} 层`,
            },
            {
              key: "created",
              label: "创建时间",
              children: dayjs(task.created_at).format("YYYY-MM-DD HH:mm:ss"),
            },
            {
              key: "fetch",
              label: "抓取方式占比",
              children:
                fetchTotal > 0 ? (
                  <Space>
                    {task.fetch_stats.map((s) => (
                      <Tag key={s.fetch_method}>
                        {FETCH_LABELS[s.fetch_method] ?? s.fetch_method} {s.count}
                      </Tag>
                    ))}
                  </Space>
                ) : (
                  <Typography.Text type="secondary">暂无页面</Typography.Text>
                ),
            },
            {
              key: "domains",
              label: "域名分布 Top",
              children: task.domain_stats.length > 0 ? (
                <Tooltip
                  title={task.domain_stats
                    .map((d) => `${d.domain}: ${d.crawled}/${d.total}`)
                    .join("，")}
                >
                  <span>{task.domain_stats[0]?.domain} 等</span>
                </Tooltip>
              ) : (
                <Typography.Text type="secondary">暂无</Typography.Text>
              ),
            },
            {
              key: "lastError",
              label: "最新异常",
              children: task.last_error ? (
                <Tooltip title={task.last_error}>
                  <Typography.Text
                    type="danger"
                    ellipsis
                    style={{ maxWidth: 360, display: "inline-block" }}
                  >
                    {task.last_error}
                  </Typography.Text>
                </Tooltip>
              ) : (
                <Typography.Text type="secondary">无</Typography.Text>
              ),
            },
          ]}
        />
      </Card>

      <Card>
        <Tabs
          items={[
            {
              key: "urls",
              label: "URL 队列",
              children: <UrlQueueTab taskId={id} />,
            },
            {
              key: "pages",
              label: "已抓取页面",
              children: <PagesTab taskId={id} />,
            },
            {
              key: "errors",
              label: "异常记录",
              children: <ErrorsTab taskId={id} />,
            },
            {
              key: "logs",
              label: "实时日志",
              children: (
                <LogTerminal
                  taskId={id}
                  taskRunning={task.task_status === "running"}
                />
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}

// ---- Tab 1: URL 队列 ----

function UrlQueueTab({ taskId }: { taskId: number }) {
  const [items, setItems] = useState<UrlItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [status, setStatus] = useState<UrlStatus | undefined>(undefined);
  const [loading, setLoading] = useState(false);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await client.get<PageResponse<UrlItem>>(
        `/api/v1/tasks/${taskId}/urls`,
        { params: { page, page_size: pageSize, status } },
      );
      setItems(data.items);
      setTotal(data.total);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, [taskId, page, pageSize, status]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), TASK_REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const handleRetry = async () => {
    try {
      const { data } = await client.post<UrlRetryResponse>(
        `/api/v1/tasks/${taskId}/urls/retry`,
        { url_ids: selectedIds },
      );
      message.success(data.message);
      setSelectedIds([]);
      void refresh();
    } catch {
      // 错误提示由拦截器统一弹出（如 running 状态 409 冲突）
    }
  };

  const columns = [
    {
      title: "URL",
      dataIndex: "url",
      ellipsis: true,
      render: (url: string) => (
        <Tooltip title={url}>
          <Typography.Text style={{ fontSize: 12 }}>{url}</Typography.Text>
        </Tooltip>
      ),
    },
    {
      title: "深度",
      dataIndex: "depth",
      width: 70,
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 100,
      render: (s: string) => (
        <Tag color={URL_STATUS_COLORS[s]}>{URL_STATUS_LABELS[s] ?? s}</Tag>
      ),
    },
    {
      title: "重试次数",
      dataIndex: "retry_count",
      width: 90,
    },
    {
      title: "失败原因",
      dataIndex: "last_error",
      ellipsis: true,
      render: (err: string | null) =>
        err ? (
          <Tooltip title={err}>
            <Typography.Text type="danger" style={{ fontSize: 12 }}>
              {err}
            </Typography.Text>
          </Tooltip>
        ) : (
          "-"
        ),
    },
    {
      title: "创建时间",
      dataIndex: "created_at",
      width: 160,
      render: (ts: string) => dayjs(ts).format("MM-DD HH:mm:ss"),
    },
  ];

  return (
    <div>
      <Space style={{ marginBottom: 12 }}>
        <Select
          allowClear
          placeholder="按状态筛选"
          style={{ width: 130 }}
          value={status}
          onChange={(v) => {
            setPage(1);
            setStatus(v ?? undefined);
          }}
          options={Object.entries(URL_STATUS_LABELS).map(([value, label]) => ({
            value,
            label,
          }))}
        />
        <Tooltip title="仅失败 URL 可勾选重试；任务运行中需先暂停">
          <Button
            icon={<ReloadOutlined />}
            disabled={selectedIds.length === 0}
            onClick={handleRetry}
          >
            重试选中 URL（{selectedIds.length}）
          </Button>
        </Tooltip>
      </Space>
      <Table<UrlItem>
        rowKey="id"
        size="small"
        columns={columns}
        dataSource={items}
        loading={loading}
        rowSelection={{
          selectedRowKeys: selectedIds,
          onChange: (keys) => setSelectedIds(keys as number[]),
          getCheckboxProps: (row) =>
            ({ disabled: row.status !== "failed" }) as never,
        }}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
          },
        }}
      />
    </div>
  );
}

// ---- Tab 3: 异常记录 ----

function ErrorsTab({ taskId }: { taskId: number }) {
  const [items, setItems] = useState<TaskErrorItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [stage, setStage] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await client.get<PageResponse<TaskErrorItem>>(
        `/api/v1/tasks/${taskId}/errors`,
        { params: { page, page_size: pageSize, stage } },
      );
      setItems(data.items);
      setTotal(data.total);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, [taskId, page, pageSize, stage]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), TASK_REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const columns = [
    {
      title: "时间",
      dataIndex: "created_at",
      width: 160,
      render: (ts: string) => dayjs(ts).format("MM-DD HH:mm:ss"),
    },
    {
      title: "阶段",
      dataIndex: "stage",
      width: 90,
      render: (s: string) => (
        <Tag color={STAGE_COLORS[s]}>{STAGE_LABELS[s] ?? s}</Tag>
      ),
    },
    {
      title: "异常类型",
      dataIndex: "error_type",
      width: 140,
      render: (t: string) => (
        <Typography.Text style={{ fontSize: 12 }}>{t}</Typography.Text>
      ),
    },
    {
      title: "异常信息",
      dataIndex: "message",
      ellipsis: true,
      render: (msg: string, row: TaskErrorItem) => {
        const ctx = row.context as Record<string, unknown>;
        const url = typeof ctx.url === "string" ? ctx.url : null;
        return (
          <Tooltip
            title={
              url ? (
                <span>
                  <div style={{ marginBottom: 4 }}>{msg}</div>
                  <div style={{ color: "#aaa", fontSize: 12 }}>{url}</div>
                </span>
              ) : (
                msg
              )
            }
          >
            <Typography.Text type="danger" style={{ fontSize: 12 }}>
              {msg}
            </Typography.Text>
          </Tooltip>
        );
      },
    },
  ];

  return (
    <div>
      <Space style={{ marginBottom: 12 }}>
        <Select
          allowClear
          placeholder="按阶段筛选"
          style={{ width: 130 }}
          value={stage}
          onChange={(v) => {
            setPage(1);
            setStage(v ?? undefined);
          }}
          options={Object.entries(STAGE_LABELS).map(([value, label]) => ({
            value,
            label,
          }))}
        />
      </Space>
      <Table<TaskErrorItem>
        rowKey="id"
        size="small"
        columns={columns}
        dataSource={items}
        loading={loading}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
          },
        }}
      />
    </div>
  );
}

// ---- Tab 2: 已抓取页面 ----

function PagesTab({ taskId }: { taskId: number }) {
  const [items, setItems] = useState<PageSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [httpCount, setHttpCount] = useState(0);
  const [pwCount, setPwCount] = useState(0);

  const pageSize = 20;

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [listResp, statResp] = await Promise.all([
        client.get<PageResponse<PageSummary>>("/api/v1/pages", {
          params: { task_id: taskId, page, page_size: pageSize },
        }),
        client.get<TaskDetail>(`/api/v1/tasks/${taskId}`),
      ]);
      setItems(listResp.data.items);
      setTotal(listResp.data.total);
      const stats = statResp.data.fetch_stats;
      setHttpCount(
        stats.filter((s) => s.fetch_method === "scrapy_http")[0]?.count ?? 0,
      );
      setPwCount(
        stats.filter((s) => s.fetch_method === "playwright")[0]?.count ?? 0,
      );
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, [taskId, page]);

  useEffect(() => {
    void refresh();
    // 与 URL 队列一致：任务运行期间 10s 轮询，保证新抓取页面实时可见
    const timer = setInterval(() => void refresh(), TASK_REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const totalFetched = httpCount + pwCount;
  const httpPct = totalFetched > 0 ? Math.round((httpCount * 100) / totalFetched) : 0;
  const pwPct = totalFetched > 0 ? Math.round((pwCount * 100) / totalFetched) : 0;

  const columns = [
    {
      title: "URL",
      dataIndex: "url",
      ellipsis: true,
      render: (url: string, row: PageSummary) => (
        <Tooltip title={row.final_url}>
          <Typography.Text style={{ fontSize: 12 }}>{url}</Typography.Text>
        </Tooltip>
      ),
    },
    {
      title: "状态码",
      dataIndex: "status_code",
      width: 90,
      render: (code: number | null) =>
        code !== null && code >= 400 ? (
          <Typography.Text type="danger">{code}</Typography.Text>
        ) : (
          code
        ),
    },
    {
      title: "抓取方式",
      dataIndex: "fetch_method",
      width: 110,
      render: (method: string | null) => (
        <Tag color={method === "playwright" ? "purple" : "blue"}>
          {FETCH_LABELS[method ?? ""] ?? method ?? "-"}
        </Tag>
      ),
    },
    {
      title: "耗时 (ms)",
      dataIndex: "fetch_duration",
      width: 100,
      render: (d: number | null) => d ?? "-",
    },
    {
      title: "大小",
      dataIndex: "content_length",
      width: 100,
      render: (len: number | null) =>
        len !== null ? `${(len / 1024).toFixed(1)} KB` : "-",
    },
    {
      title: "采集时间",
      dataIndex: "fetched_at",
      width: 160,
      render: (ts: string) => dayjs(ts).format("MM-DD HH:mm:ss"),
    },
  ];

  return (
    <div>
      <Space size={24} style={{ marginBottom: 12 }}>
        <Statistic title="HTTP 抓取" value={httpCount} suffix={`（${httpPct}%）`} />
        <Statistic title="Playwright 渲染" value={pwCount} suffix={`（${pwPct}%）`} />
        <Statistic title="页面总数" value={total} />
      </Space>
      <Table<PageSummary>
        rowKey="id"
        size="small"
        columns={columns}
        dataSource={items}
        loading={loading}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: false,
          onChange: (p) => setPage(p),
        }}
      />
    </div>
  );
}
