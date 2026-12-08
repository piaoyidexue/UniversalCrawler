// 页面快照页：抓取页面列表（任务/抓取方式/URL 筛选），点击行打开安全预览弹窗。
import {
  Button,
  Card,
  Input,
  InputNumber,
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
import type { PageResponse, PageSummary } from "../api/types";
import PageDetailModal from "../components/PageDetailModal";

const FETCH_LABELS: Record<string, string> = {
  scrapy_http: "HTTP",
  playwright: "Playwright",
};

export default function PagesPage() {
  const [items, setItems] = useState<PageSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [taskId, setTaskId] = useState<number | null>(null);
  const [fetchMethod, setFetchMethod] = useState<string | undefined>(undefined);
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(false);
  const [previewId, setPreviewId] = useState<number | null>(null);

  const pageSize = 20;

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await client.get<PageResponse<PageSummary>>("/api/v1/pages", {
        params: {
          page,
          page_size: pageSize,
          task_id: taskId ?? undefined,
          fetch_method: fetchMethod,
          keyword: keyword || undefined,
        },
      });
      setItems(data.items);
      setTotal(data.total);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, [page, taskId, fetchMethod, keyword]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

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
      title: "任务",
      dataIndex: "task_id",
      width: 70,
    },
    {
      title: "状态码",
      dataIndex: "status_code",
      width: 90,
      render: (code: number | null) =>
        code !== null && code >= 400 ? (
          <Typography.Text type="danger">{code}</Typography.Text>
        ) : (
          code ?? "-"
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
    {
      title: "操作",
      key: "actions",
      width: 90,
      render: (_: unknown, row: PageSummary) => (
        <Button size="small" type="link" onClick={() => setPreviewId(row.id)}>
          预览
        </Button>
      ),
    },
  ];

  return (
    <Card title="页面快照">
      <Space style={{ marginBottom: 16 }} wrap>
        <InputNumber
          placeholder="任务 ID"
          min={1}
          style={{ width: 120 }}
          value={taskId}
          onChange={(v) => {
            setPage(1);
            setTaskId(v ?? null);
          }}
        />
        <Select
          allowClear
          placeholder="抓取方式"
          style={{ width: 140 }}
          value={fetchMethod}
          onChange={(v) => {
            setPage(1);
            setFetchMethod(v);
          }}
          options={[
            { value: "scrapy_http", label: "HTTP" },
            { value: "playwright", label: "Playwright" },
          ]}
        />
        <Input.Search
          allowClear
          placeholder="按最终 URL 搜索"
          style={{ width: 260 }}
          onSearch={(v) => {
            setPage(1);
            setKeyword(v.trim());
          }}
        />
      </Space>
      <Table<PageSummary>
        rowKey="id"
        columns={columns}
        dataSource={items}
        loading={loading}
        size="small"
        onRow={(row) => ({
          style: { cursor: "pointer" },
          onClick: () => setPreviewId(row.id),
        })}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: false,
          showTotal: (t) => `共 ${t} 个页面`,
          onChange: (p) => setPage(p),
        }}
      />
      <PageDetailModal onClose={() => setPreviewId(null)} pageId={previewId} />
    </Card>
  );
}
