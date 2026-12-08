// 解析队列管理页：crawl_parse_task 状态监控 + 失败原因 + 批量重解析向导弹窗。
import {
  Badge,
  Button,
  Form,
  Input,
  InputNumber,
  message,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import dayjs from "dayjs";
import { useCallback, useEffect, useState } from "react";

import client from "../api/client";
import type {
  PageResponse,
  ParseTaskItem,
  ReparseResponse,
} from "../api/types";

const REFRESH_INTERVAL_MS = 10_000;

const PARSE_STATUS_COLORS: Record<string, string> = {
  pending: "default",
  retry: "warning",
  running: "processing",
  completed: "success",
  failed: "error",
};

const PARSE_STATUS_LABELS: Record<string, string> = {
  pending: "待处理",
  retry: "待重试",
  running: "解析中",
  completed: "已完成",
  failed: "失败",
};

interface ReparseFormValues {
  task_id?: number;
  page_type?: string;
  page_ids_text?: string;
  parser_type: string;
  parser_version: string;
}

export default function ParseQueuePage() {
  const [items, setItems] = useState<ParseTaskItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [form] = Form.useForm<ReparseFormValues>();

  const [pageSize, setPageSize] = useState(20);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await client.get<PageResponse<ParseTaskItem>>(
        "/api/v1/parse-tasks",
        { params: { page, page_size: pageSize, status } },
      );
      setItems(data.items);
      setTotal(data.total);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, [page, status]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), REFRESH_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const handleReparse = async () => {
    const values = await form.validateFields();
    const pageIds = (values.page_ids_text ?? "")
      .split(/[\n,，\s]+/)
      .map((s) => s.trim())
      .filter((s) => s.length > 0)
      .map(Number);
    if (pageIds.some((n) => Number.isNaN(n))) {
      message.error("page_ids 需为数字（逗号/换行分隔）");
      return;
    }
    if (!values.task_id && !values.page_type && pageIds.length === 0) {
      message.error("请至少指定一种目标范围：任务 ID / 页面类型 / 页面 ID 列表");
      return;
    }
    setSubmitting(true);
    try {
      const { data } = await client.post<ReparseResponse>(
        "/api/v1/parse-tasks/reparse",
        {
          task_id: values.task_id,
          page_type: values.page_type,
          page_ids: pageIds.length > 0 ? pageIds : undefined,
          parser_type: values.parser_type,
          parser_version: values.parser_version,
        },
      );
      message.success(`${data.message}（版本 ${data.parser_version}）`);
      setWizardOpen(false);
      form.resetFields();
      void refresh();
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setSubmitting(false);
    }
  };

  const columns = [
    {
      title: "ID",
      dataIndex: "id",
      width: 70,
    },
    {
      title: "页面",
      dataIndex: "page_id",
      width: 80,
    },
    {
      title: "URL",
      dataIndex: "final_url",
      ellipsis: true,
      render: (url: string | null) => (
        <Tooltip title={url}>
          <Typography.Text style={{ fontSize: 12 }}>{url ?? "-"}</Typography.Text>
        </Tooltip>
      ),
    },
    {
      title: "解析器",
      dataIndex: "parser_type",
      width: 110,
    },
    {
      title: "版本",
      dataIndex: "parser_version",
      width: 110,
      render: (v: string) => <Tag>{v}</Tag>,
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 100,
      render: (s: string) => (
        <Badge
          status={
            (PARSE_STATUS_COLORS[s] as
              | "default"
              | "warning"
              | "processing"
              | "success"
              | "error") ?? "default"
          }
          text={PARSE_STATUS_LABELS[s] ?? s}
        />
      ),
    },
    {
      title: "失败原因",
      dataIndex: "error_message",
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
      <Space style={{ marginBottom: 16 }}>
        <Select
          allowClear
          placeholder="按状态筛选"
          style={{ width: 140 }}
          value={status}
          onChange={(v) => {
            setPage(1);
            setStatus(v);
          }}
          options={Object.entries(PARSE_STATUS_LABELS).map(([value, label]) => ({
            value,
            label,
          }))}
        />
        <Button type="primary" onClick={() => setWizardOpen(true)}>
          批量重解析
        </Button>
      </Space>
      <Table<ParseTaskItem>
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
          showTotal: (t) => `共 ${t} 条解析任务`,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
          },
        }}
      />
      <Modal
        title="批量离线重解析向导"
        open={wizardOpen}
        onOk={handleReparse}
        onCancel={() => setWizardOpen(false)}
        confirmLoading={submitting}
        okText="发起重解析"
        width={560}
      >
        <Form<ReparseFormValues>
          form={form}
          layout="vertical"
          initialValues={{ parser_type: "auto", parser_version: "article-v2" }}
        >
          <Form.Item label="目标范围（至少选一种）">
            <Space direction="vertical" style={{ width: "100%" }}>
              <Form.Item name="task_id" noStyle>
                <InputNumber
                  placeholder="按任务 ID"
                  min={1}
                  style={{ width: 200 }}
                />
              </Form.Item>
              <Form.Item name="page_type" noStyle>
                <Select
                  allowClear
                  placeholder="按页面类型"
                  style={{ width: 200 }}
                  options={["article", "product", "list", "generic"].map((t) => ({
                    value: t,
                    label: t,
                  }))}
                />
              </Form.Item>
              <Form.Item name="page_ids_text" noStyle>
                <Input.TextArea
                  rows={2}
                  placeholder="按页面 ID 列表（逗号或换行分隔，最多 500 个）"
                />
              </Form.Item>
            </Space>
          </Form.Item>
          <Form.Item
            name="parser_type"
            label="解析器类型"
            rules={[{ required: true, message: "请选择解析器类型" }]}
          >
            <Select
              options={[
                { value: "auto", label: "auto（按页面自动选择）" },
                { value: "article", label: "article（正文提取）" },
                { value: "product", label: "product（商品解析）" },
                { value: "generic", label: "generic（通用兜底）" },
              ]}
            />
          </Form.Item>
          <Form.Item
            name="parser_version"
            label="目标版本（写入新版本快照，用于版本对比）"
            rules={[{ required: true, message: "请填写版本号" }]}
            extra="建议使用递增语义版本，例如 article-v2 / article-v3"
          >
            <Input placeholder="例如 article-v2" maxLength={50} />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
