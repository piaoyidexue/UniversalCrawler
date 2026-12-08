// 任务管理页：任务表格（状态徽标/渲染模式/进度条/操作列）+ 新建任务弹窗。
// 列表每 10 秒静默刷新，保证"创建 -> 自动运行 -> 暂停 -> 恢复 -> 取消"闭环实时可见。
import {
  DeleteOutlined,
  PauseCircleOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  StopOutlined,
} from "@ant-design/icons";
import {
  Button,
  Card,
  Input,
  message,
  Popconfirm,
  Progress,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import dayjs from "dayjs";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import client from "../api/client";
import type {
  PageResponse,
  TaskCreateResponse,
  TaskStatus,
  TaskSummary,
} from "../api/types";
import CreateTaskModal from "../components/CreateTaskModal";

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

const RENDER_LABELS: Record<string, string> = {
  auto: "auto",
  http: "http",
  browser: "browser",
};

export default function TasksPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<TaskSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [status, setStatus] = useState<TaskStatus | undefined>(undefined);
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await client.get<PageResponse<TaskSummary>>("/api/v1/tasks", {
        params: { page, page_size: pageSize, status, keyword: keyword || undefined },
      });
      setItems(data.items);
      setTotal(data.total);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, status, keyword]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), REFRESH_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const handleAction = async (taskId: number, action: string, tip: string) => {
    try {
      const { data } = await client.post<{ message: string }>(
        `/api/v1/tasks/${taskId}/${action}`,
      );
      message.success(data.message || tip);
      void refresh();
    } catch {
      // 错误提示由拦截器统一弹出
    }
  };

  const handleDelete = async (taskId: number) => {
    try {
      await client.delete(`/api/v1/tasks/${taskId}`);
      message.success("任务已删除");
      void refresh();
    } catch {
      // 错误提示由拦截器统一弹出
    }
  };

  const handleCreated = (task: TaskCreateResponse) => {
    message.success(`任务「${task.task_name}」已创建并进入调度队列`);
    setCreateOpen(false);
    setPage(1);
    void refresh();
  };

  const columns = [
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
      render: (s: string) => (
        <Tag color={STATUS_COLORS[s]}>{STATUS_LABELS[s] ?? s}</Tag>
      ),
    },
    {
      title: "渲染模式",
      dataIndex: "render_mode",
      width: 110,
      render: (mode: string) => <Tag>{RENDER_LABELS[mode] ?? mode}</Tag>,
    },
    {
      title: "进度",
      dataIndex: "progress_percent",
      width: 200,
      render: (percent: number, row: TaskSummary) => (
        <Space>
          <Progress percent={percent} size="small" style={{ width: 120 }} showInfo={false} />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {row.crawled_urls}/{row.max_pages}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "失败数",
      dataIndex: "failed_urls",
      width: 90,
      render: (failed: number) =>
        failed > 0 ? <Typography.Text type="danger">{failed}</Typography.Text> : 0,
    },
    {
      title: "创建时间",
      dataIndex: "created_at",
      width: 170,
      render: (ts: string) => dayjs(ts).format("YYYY-MM-DD HH:mm"),
    },
    {
      title: "操作",
      key: "actions",
      width: 260,
      render: (_: unknown, row: TaskSummary) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => navigate(`/tasks/${row.id}`)}>
            详情
          </Button>
          {row.task_status === "running" && (
            <Button
              size="small"
              type="link"
              icon={<PauseCircleOutlined />}
              onClick={() => handleAction(row.id, "pause", "暂停信号已发送")}
            >
              暂停
            </Button>
          )}
          {row.task_status === "paused" && (
            <Button
              size="small"
              type="link"
              icon={<PlayCircleOutlined />}
              onClick={() => handleAction(row.id, "resume", "任务已恢复")}
            >
              恢复
            </Button>
          )}
          {["running", "pending", "paused"].includes(row.task_status) && (
            <Popconfirm
              title="确认取消该任务？"
              description="运行中的任务将发送取消信号后停止"
              onConfirm={() => handleAction(row.id, "cancel", "取消信号已发送")}
            >
              <Button size="small" type="link" danger icon={<StopOutlined />}>
                取消
              </Button>
            </Popconfirm>
          )}
          {row.task_status !== "running" && (
            <Popconfirm
              title="确认删除该任务？"
              description="任务记录将被移除（软删除）"
              onConfirm={() => handleDelete(row.id)}
            >
              <Button size="small" type="link" danger icon={<DeleteOutlined />}>
                删除
              </Button>
            </Popconfirm>
          )}
        </Space>
      ),
    },
  ];

  return (
    <Card
      title="任务管理"
      extra={
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
          新建任务
        </Button>
      }
    >
      <Space style={{ marginBottom: 16 }}>
        <Select
          allowClear
          placeholder="按状态筛选"
          style={{ width: 140 }}
          value={status}
          onChange={(v) => {
            setPage(1);
            setStatus(v ?? undefined);
          }}
          options={Object.entries(STATUS_LABELS).map(([value, label]) => ({
            value,
            label,
          }))}
        />
        <Input.Search
          allowClear
          placeholder="按任务名称搜索"
          style={{ width: 240 }}
          onSearch={(v) => {
            setPage(1);
            setKeyword(v.trim());
          }}
        />
      </Space>
      <Table<TaskSummary>
        rowKey="id"
        columns={columns}
        dataSource={items}
        loading={loading}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 个任务`,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
          },
        }}
      />
      <CreateTaskModal
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onCreated={handleCreated}
      />
    </Card>
  );
}
