// 调度计划页：计划列表（类型/触发规则/启用开关/下次运行/上次任务）+ 新建/编辑弹窗 + 执行历史抽屉。
// 列表每 10 秒静默刷新；立即触发在任务活动时会被后端 409 重叠保护拦截（拦截器统一 Toast）。
import {
  ClockCircleOutlined,
  DeleteOutlined,
  EditOutlined,
  HistoryOutlined,
  PlayCircleOutlined,
  PlusOutlined,
} from "@ant-design/icons";
import {
  Button,
  Card,
  Drawer,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from "antd";
import dayjs from "dayjs";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import client from "../api/client";
import type {
  PageResponse,
  ScheduleCreateRequest,
  ScheduleItem,
  ScheduleRunItem,
  ScheduleType,
} from "../api/types";

const REFRESH_INTERVAL_MS = 10_000;

const TYPE_LABELS: Record<string, string> = {
  interval: "周期",
  cron: "Cron",
};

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

const RUN_STATUS_LABELS: Record<string, string> = {
  triggered: "已触发",
  skipped: "已跳过",
  failed: "失败",
};

// 逐行解析种子 URL（与 CreateTaskModal 一致的校验口径）
function parseSeedUrls(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

function validateSeedUrls(_rule: unknown, value: string) {
  const urls = parseSeedUrls(value ?? "");
  if (urls.length === 0) {
    return Promise.reject(new Error("请至少填写一个种子 URL"));
  }
  const invalid = urls.find((u) => !/^https?:\/\/.+/i.test(u));
  if (invalid) {
    return Promise.reject(new Error(`不是合法的 http(s) URL：${invalid}`));
  }
  return Promise.resolve();
}

// cron 表达式宽松校验：5 段，由后端 croniter.is_valid 做最终校验
function validateCronExpr(_rule: unknown, value: string) {
  const trimmed = (value ?? "").trim();
  if (!trimmed) {
    return Promise.reject(new Error("请输入 cron 表达式"));
  }
  if (trimmed.split(/\s+/).length !== 5) {
    return Promise.reject(new Error("cron 表达式应为 5 段（分 时 日 月 周）"));
  }
  return Promise.resolve();
}

function formatInterval(seconds: number | null): string {
  if (!seconds) return "-";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `每 ${minutes} 分钟`;
  const hours = minutes / 60;
  if (hours < 24) return `每 ${hours} 小时`;
  return `每 ${hours / 24} 天`;
}

// ---- 新建 / 编辑弹窗 ----

interface ScheduleFormModalProps {
  open: boolean;
  editing: ScheduleItem | null;
  onCancel: () => void;
  onSaved: () => void;
}

interface ScheduleFormValues {
  name: string;
  schedule_type: ScheduleType;
  interval_minutes?: number;
  cron_expr?: string;
  seed_urls: string;
  scope: "domain" | "host";
  max_depth: number;
  max_pages: number;
  render_mode: "http" | "browser" | "auto";
  save_raw: boolean;
}

function ScheduleFormModal({ open, editing, onCancel, onSaved }: ScheduleFormModalProps) {
  const [form] = Form.useForm<ScheduleFormValues>();
  const [submitting, setSubmitting] = useState(false);
  const scheduleType = Form.useWatch("schedule_type", form) ?? "interval";

  // 打开时回填编辑数据或重置为默认值（destroyOnHidden 下每次打开重建表单）
  useEffect(() => {
    if (!open) return;
    if (editing) {
      const cfg = editing.task_config;
      form.setFieldsValue({
        name: editing.name,
        schedule_type: (editing.schedule_type as ScheduleType) ?? "interval",
        interval_minutes: editing.interval_seconds
          ? Math.round(editing.interval_seconds / 60)
          : undefined,
        cron_expr: editing.cron_expr ?? undefined,
        seed_urls: (cfg.seed_urls ?? []).join("\n"),
        scope: cfg.scope ?? "domain",
        max_depth: cfg.max_depth ?? 3,
        max_pages: cfg.max_pages ?? 1000,
        render_mode: cfg.render_mode ?? "auto",
        save_raw: cfg.save_raw ?? true,
      });
    } else {
      form.resetFields();
    }
  }, [open, editing, form]);

  const handleOk = async () => {
    const values = await form.validateFields();
    const payload: ScheduleCreateRequest = {
      name: values.name.trim(),
      schedule_type: values.schedule_type,
      interval_seconds:
        values.schedule_type === "interval" ? (values.interval_minutes ?? 0) * 60 : null,
      cron_expr: values.schedule_type === "cron" ? (values.cron_expr ?? "").trim() : null,
      task_config: {
        seed_urls: parseSeedUrls(values.seed_urls),
        scope: values.scope,
        max_depth: values.max_depth,
        max_pages: values.max_pages,
        render_mode: values.render_mode,
        save_raw: values.save_raw,
      },
    };
    setSubmitting(true);
    try {
      if (editing) {
        await client.put(`/api/v1/schedules/${editing.id}`, payload);
        message.success("调度计划已更新");
      } else {
        await client.post("/api/v1/schedules", payload);
        message.success("调度计划已创建");
      }
      form.resetFields();
      onSaved();
    } catch {
      // 错误提示由拦截器统一弹出（含 SSRF 拦截详情）
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = () => {
    form.resetFields();
    onCancel();
  };

  return (
    <Modal
      title={editing ? "编辑调度计划" : "新建调度计划"}
      open={open}
      onOk={handleOk}
      onCancel={handleCancel}
      confirmLoading={submitting}
      okText={editing ? "保 存" : "创 建"}
      width={640}
      destroyOnHidden
    >
      <Form<ScheduleFormValues>
        form={form}
        layout="vertical"
        initialValues={{
          schedule_type: "interval",
          scope: "domain",
          max_depth: 3,
          max_pages: 1000,
          render_mode: "auto",
          save_raw: true,
        }}
        preserve={false}
      >
        <Form.Item
          name="name"
          label="计划名称"
          rules={[{ required: true, whitespace: true, message: "请输入计划名称" }]}
        >
          <Input placeholder="例如：公司官网每日采集" maxLength={200} />
        </Form.Item>
        <Form.Item name="schedule_type" label="触发方式">
          <Radio.Group
            options={[
              { value: "interval", label: "固定间隔" },
              { value: "cron", label: "Cron 表达式" },
            ]}
          />
        </Form.Item>
        {scheduleType === "interval" ? (
          <Form.Item
            name="interval_minutes"
            label="运行间隔（分钟）"
            rules={[{ required: true, message: "请设置运行间隔" }]}
            extra="最小 1 分钟；上一次任务未结束时会跳过本次触发"
          >
            <InputNumber min={1} max={525_600} style={{ width: 200 }} />
          </Form.Item>
        ) : (
          <Form.Item
            name="cron_expr"
            label="Cron 表达式"
            rules={[{ validator: validateCronExpr }]}
            extra="标准 5 段格式，基于 UTC 时间，例如：0 3 * * * 表示每天 03:00"
          >
            <Input placeholder="0 3 * * *" maxLength={100} />
          </Form.Item>
        )}
        <Form.Item
          name="seed_urls"
          label="种子 URL（每行一个，支持批量粘贴）"
          rules={[{ validator: validateSeedUrls }]}
          extra="仅支持 http/https；内网地址会被 SSRF 防护拦截"
        >
          <Input.TextArea
            rows={4}
            placeholder={"https://example.com/\nhttps://example.com/docs/"}
          />
        </Form.Item>
        <Form.Item name="scope" label="采集范围">
          <Radio.Group
            options={[
              { value: "domain", label: "整个域名（含子域）" },
              { value: "host", label: "仅当前主机（不含子域）" },
            ]}
          />
        </Form.Item>
        <Form.Item
          name="max_depth"
          label="最大抓取深度（层）"
          rules={[{ required: true, message: "请设置抓取深度" }]}
        >
          <InputNumber min={0} max={20} style={{ width: 160 }} />
        </Form.Item>
        <Form.Item
          name="max_pages"
          label="最大页面数（页）"
          rules={[{ required: true, message: "请设置最大页面数" }]}
        >
          <InputNumber min={1} max={1_000_000} style={{ width: 200 }} />
        </Form.Item>
        <Form.Item name="render_mode" label="渲染模式">
          <Select
            options={[
              { value: "auto", label: "auto（自动判断）" },
              { value: "http", label: "http（纯 HTTP 请求）" },
              { value: "browser", label: "browser（Playwright 渲染）" },
            ]}
          />
        </Form.Item>
        <Form.Item name="save_raw" label="保存原始 HTML 快照" valuePropName="checked">
          <Switch />
        </Form.Item>
      </Form>
    </Modal>
  );
}

// ---- 调度计划主页面 ----

export default function SchedulesPage() {
  const [items, setItems] = useState<ScheduleItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<ScheduleItem | null>(null);

  const [historyOpen, setHistoryOpen] = useState(false);
  const [historySchedule, setHistorySchedule] = useState<ScheduleItem | null>(null);
  const [runs, setRuns] = useState<ScheduleRunItem[]>([]);
  const [runsTotal, setRunsTotal] = useState(0);
  const [runsPage, setRunsPage] = useState(1);
  const [runsPageSize, setRunsPageSize] = useState(10);
  const [runsLoading, setRunsLoading] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await client.get<PageResponse<ScheduleItem>>("/api/v1/schedules", {
        params: { page, page_size: pageSize, keyword: keyword || undefined },
      });
      setItems(data.items);
      setTotal(data.total);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, keyword]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), REFRESH_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  // 执行历史抽屉数据拉取（翻页/打开时）
  useEffect(() => {
    if (!historyOpen || !historySchedule) return;
    const load = async () => {
      setRunsLoading(true);
      try {
        const { data } = await client.get<PageResponse<ScheduleRunItem>>(
          `/api/v1/schedules/${historySchedule.id}/runs`,
          { params: { page: runsPage, page_size: runsPageSize } },
        );
        setRuns(data.items);
        setRunsTotal(data.total);
      } catch {
        // 错误提示由拦截器统一弹出
      } finally {
        setRunsLoading(false);
      }
    };
    void load();
  }, [historyOpen, historySchedule, runsPage, runsPageSize]);

  const handleToggleEnabled = async (row: ScheduleItem, enabled: boolean) => {
    try {
      const { data } = await client.post<{ message: string }>(
        `/api/v1/schedules/${row.id}/${enabled ? "enable" : "disable"}`,
      );
      message.success(data.message || (enabled ? "计划已启用" : "计划已禁用"));
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      void refresh();
    }
  };

  const handleRunNow = async (row: ScheduleItem) => {
    try {
      const { data } = await client.post<{ task_id: number | null; message: string }>(
        `/api/v1/schedules/${row.id}/run`,
      );
      message.success(`任务已创建（ID: ${data.task_id}），可在任务管理页查看`);
      void refresh();
    } catch {
      // 409 重叠保护等错误由拦截器统一弹出
    }
  };

  const handleDelete = async (row: ScheduleItem) => {
    try {
      await client.delete(`/api/v1/schedules/${row.id}`);
      message.success("调度计划已删除");
      void refresh();
    } catch {
      // 错误提示由拦截器统一弹出
    }
  };

  const openHistory = (row: ScheduleItem) => {
    setHistorySchedule(row);
    setRunsPage(1);
    setHistoryOpen(true);
  };

  const columns = [
    {
      title: "计划名称",
      dataIndex: "name",
      render: (name: string, row: ScheduleItem) => (
        <Space size={6}>
          <Typography.Text strong>{name}</Typography.Text>
          <Tag color={row.schedule_type === "cron" ? "geekblue" : "blue"}>
            {TYPE_LABELS[row.schedule_type] ?? row.schedule_type}
          </Tag>
        </Space>
      ),
    },
    {
      title: "触发规则",
      key: "rule",
      width: 160,
      render: (_: unknown, row: ScheduleItem) =>
        row.schedule_type === "cron" ? (
          <Typography.Text code>{row.cron_expr}</Typography.Text>
        ) : (
          formatInterval(row.interval_seconds)
        ),
    },
    {
      title: "启用",
      dataIndex: "enabled",
      width: 70,
      render: (enabled: boolean, row: ScheduleItem) => (
        <Switch
          checked={enabled}
          size="small"
          onChange={(checked) => handleToggleEnabled(row, checked)}
        />
      ),
    },
    {
      title: "下次运行",
      dataIndex: "next_run_at",
      width: 170,
      render: (ts: string, row: ScheduleItem) =>
        row.enabled ? dayjs(ts).format("YYYY-MM-DD HH:mm") : "-",
    },
    {
      title: "上次运行",
      dataIndex: "last_run_at",
      width: 170,
      render: (ts: string | null) => (ts ? dayjs(ts).format("YYYY-MM-DD HH:mm") : "-"),
    },
    {
      title: "上次任务",
      key: "last_task",
      width: 150,
      render: (_: unknown, row: ScheduleItem) =>
        row.last_task_id ? (
          <Space size={6}>
            <Link to={`/tasks/${row.last_task_id}`}>#{row.last_task_id}</Link>
            {row.last_task_status && (
              <Tag color={STATUS_COLORS[row.last_task_status]}>
                {STATUS_LABELS[row.last_task_status] ?? row.last_task_status}
              </Tag>
            )}
          </Space>
        ) : (
          "-"
        ),
    },
    {
      title: "执行次数",
      dataIndex: "run_count",
      width: 90,
    },
    {
      title: "操作",
      key: "actions",
      width: 260,
      render: (_: unknown, row: ScheduleItem) => (
        <Space size={4}>
          <Popconfirm
            title="确认立即运行该计划？"
            description="将按模板立即创建一个抓取任务（不影响下次计划时间）"
            onConfirm={() => handleRunNow(row)}
          >
            <Button size="small" type="link" icon={<PlayCircleOutlined />}>
              立即运行
            </Button>
          </Popconfirm>
          <Button
            size="small"
            type="link"
            icon={<EditOutlined />}
            onClick={() => {
              setEditing(row);
              setFormOpen(true);
            }}
          >
            编辑
          </Button>
          <Button size="small" type="link" icon={<HistoryOutlined />} onClick={() => openHistory(row)}>
            历史
          </Button>
          <Popconfirm
            title="确认删除该调度计划？"
            description="删除后不再自动触发（执行历史保留）"
            onConfirm={() => handleDelete(row)}
          >
            <Button size="small" type="link" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title="调度计划"
      extra={
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => {
            setEditing(null);
            setFormOpen(true);
          }}
        >
          新建计划
        </Button>
      }
    >
      <Space style={{ marginBottom: 16 }}>
        <Input.Search
          allowClear
          placeholder="按计划名称搜索"
          style={{ width: 240 }}
          onSearch={(v) => {
            setPage(1);
            setKeyword(v.trim());
          }}
        />
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          到期后由后台调度引擎自动创建抓取任务；上一次任务未结束时跳过本次触发
        </Typography.Text>
      </Space>
      <Table<ScheduleItem>
        rowKey="id"
        columns={columns}
        dataSource={items}
        loading={loading}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 个计划`,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
          },
        }}
      />
      <ScheduleFormModal
        open={formOpen}
        editing={editing}
        onCancel={() => setFormOpen(false)}
        onSaved={() => {
          setFormOpen(false);
          setPage(1);
          void refresh();
        }}
      />
      <Drawer
        title={
          <Space>
            <ClockCircleOutlined />
            <span>执行历史{historySchedule ? `：${historySchedule.name}` : ""}</span>
          </Space>
        }
        width={720}
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
      >
        <Table<ScheduleRunItem>
          rowKey="id"
          size="small"
          columns={[
            {
              title: "触发时间",
              dataIndex: "triggered_at",
              width: 160,
              render: (ts: string) => dayjs(ts).format("YYYY-MM-DD HH:mm:ss"),
            },
            {
              title: "结果",
              dataIndex: "status",
              width: 90,
              render: (s: string) => (
                <Tag
                  color={s === "triggered" ? "success" : s === "skipped" ? "warning" : "error"}
                >
                  {RUN_STATUS_LABELS[s] ?? s}
                </Tag>
              ),
            },
            {
              title: "产生的任务",
              key: "task",
              render: (_: unknown, row: ScheduleRunItem) =>
                row.task_id ? (
                  <Space size={6}>
                    <Link to={`/tasks/${row.task_id}`}>{row.task_name ?? `#${row.task_id}`}</Link>
                    {row.task_status && (
                      <Tag color={STATUS_COLORS[row.task_status]}>
                        {STATUS_LABELS[row.task_status] ?? row.task_status}
                      </Tag>
                    )}
                  </Space>
                ) : (
                  "-"
                ),
            },
            {
              title: "说明",
              dataIndex: "error_message",
              ellipsis: true,
              render: (err: string | null, row: ScheduleRunItem) =>
                err ? (
                  <Typography.Text type="danger">{err}</Typography.Text>
                ) : row.status === "skipped" ? (
                  <Typography.Text type="secondary">上一次任务尚未结束</Typography.Text>
                ) : (
                  "-"
                ),
            },
          ]}
          dataSource={runs}
          loading={runsLoading}
          pagination={{
            current: runsPage,
            pageSize: runsPageSize,
            total: runsTotal,
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 条记录`,
            onChange: (p, ps) => {
              setRunsPage(p);
              setRunsPageSize(ps);
            },
          }}
        />
      </Drawer>
    </Card>
  );
}
