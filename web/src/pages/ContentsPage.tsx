// 解析与内容库页：内容检索（pg_trgm 标题模糊搜索）+ 详情抽屉 + 多版本 Diff 对比 + 导出。
// 顶部 Tab 切换内容库与解析队列（ParseQueuePage）。
import {
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  Empty,
  Input,
  InputNumber,
  message,
  Modal,
  Row,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import dayjs from "dayjs";
import { useCallback, useEffect, useMemo, useState } from "react";

import client from "../api/client";
import type {
  ContentItem,
  ContentVersion,
  PageResponse,
} from "../api/types";
import ParseQueuePage from "./ParseQueuePage";

const PAGE_TYPE_COLORS: Record<string, string> = {
  article: "blue",
  product: "purple",
  list: "cyan",
  generic: "default",
  unknown: "default",
};

// ---- 内容库 Tab ----

function ContentLibrary() {
  const [items, setItems] = useState<ContentItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [keyword, setKeyword] = useState("");
  const [pageType, setPageType] = useState<string | undefined>(undefined);
  const [taskId, setTaskId] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [detailItem, setDetailItem] = useState<ContentItem | null>(null);
  const [detailVersions, setDetailVersions] = useState<ContentVersion[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [diffPageId, setDiffPageId] = useState<number | null>(null);
  const [diffVersions, setDiffVersions] = useState<ContentVersion[]>([]);
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffLeft, setDiffLeft] = useState<string | null>(null);
  const [diffRight, setDiffRight] = useState<string | null>(null);

  const [pageSize, setPageSize] = useState(20);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await client.get<PageResponse<ContentItem>>(
        "/api/v1/contents",
        {
          params: {
            page,
            page_size: pageSize,
            keyword: keyword || undefined,
            page_type: pageType,
            task_id: taskId ?? undefined,
          },
        },
      );
      setItems(data.items);
      setTotal(data.total);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, [page, keyword, pageType, taskId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const openDetail = async (item: ContentItem) => {
    setDetailItem(item);
    setDetailLoading(true);
    setDetailVersions([]);
    try {
      const { data } = await client.get<ContentVersion[]>(
        `/api/v1/contents/${item.page_id}/versions`,
      );
      setDetailVersions(data);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setDetailLoading(false);
    }
  };

  const openDiff = async (item: ContentItem) => {
    setDiffPageId(item.page_id);
    setDiffLoading(true);
    setDiffVersions([]);
    setDiffLeft(null);
    setDiffRight(null);
    try {
      const { data } = await client.get<ContentVersion[]>(
        `/api/v1/contents/${item.page_id}/versions`,
      );
      setDiffVersions(data);
      // 默认并排前两个版本
      if (data.length >= 2) {
        setDiffLeft(data[0].parser_version);
        setDiffRight(data[1].parser_version);
      }
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setDiffLoading(false);
    }
  };

  const handleExport = async (fmt: "jsonl" | "csv") => {
    try {
      const resp = await client.get("/api/v1/contents/export", {
        params: {
          format: fmt,
          keyword: keyword || undefined,
          page_type: pageType,
          task_id: taskId ?? undefined,
        },
        responseType: "blob",
      });
      const url = URL.createObjectURL(resp.data as Blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `contents.${fmt === "jsonl" ? "jsonl" : "csv"}`;
      a.click();
      URL.revokeObjectURL(url);
      message.success("导出已开始下载");
    } catch {
      // 错误提示由拦截器统一弹出
    }
  };

  const detailVersion =
    detailVersions.find((v) => v.parser_version === detailItem?.parser_version) ??
    detailVersions[0];

  const columns = [
    {
      title: "标题",
      dataIndex: "title",
      ellipsis: true,
      render: (title: string | null) =>
        title ?? <Typography.Text type="secondary">（无标题）</Typography.Text>,
    },
    {
      title: "URL",
      dataIndex: "final_url",
      ellipsis: true,
      render: (url: string) => (
        <Tooltip title={url}>
          <Typography.Text style={{ fontSize: 12 }}>{url}</Typography.Text>
        </Tooltip>
      ),
    },
    {
      title: "类型",
      dataIndex: "page_type",
      width: 100,
      render: (t: string) => <Tag color={PAGE_TYPE_COLORS[t]}>{t}</Tag>,
    },
    {
      title: "置信度",
      dataIndex: "confidence",
      width: 90,
      render: (c: number) => c.toFixed(2),
    },
    {
      title: "版本",
      dataIndex: "parser_version",
      width: 120,
      render: (v: string) => <Tag>{v}</Tag>,
    },
    {
      title: "解析时间",
      dataIndex: "parsed_at",
      width: 160,
      render: (ts: string) => dayjs(ts).format("MM-DD HH:mm:ss"),
    },
    {
      title: "操作",
      key: "actions",
      width: 160,
      render: (_: unknown, row: ContentItem) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => openDetail(row)}>
            详情
          </Button>
          <Button size="small" type="link" onClick={() => openDiff(row)}>
            版本对比
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <div>
      <Space style={{ marginBottom: 16 }} wrap>
        <Input.Search
          allowClear
          placeholder="按标题模糊搜索（pg_trgm）"
          style={{ width: 260 }}
          onSearch={(v) => {
            setPage(1);
            setKeyword(v.trim());
          }}
        />
        <Select
          allowClear
          placeholder="页面类型"
          style={{ width: 140 }}
          value={pageType}
          onChange={(v) => {
            setPage(1);
            setPageType(v);
          }}
          options={["article", "product", "list", "generic"].map((t) => ({
            value: t,
            label: t,
          }))}
        />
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
        <Button onClick={() => handleExport("jsonl")}>导出 JSONL</Button>
        <Button onClick={() => handleExport("csv")}>导出 CSV</Button>
      </Space>
      <Table<ContentItem>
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
          showTotal: (t) => `共 ${t} 条结构化内容`,
          onChange: (p, ps) => {
            setPage(p);
            setPageSize(ps);
          },
        }}
      />

      <Drawer
        title={detailItem?.title ?? "内容详情"}
        open={detailItem !== null}
        onClose={() => setDetailItem(null)}
        width={720}
      >
        {detailLoading ? (
          <Typography.Text type="secondary">加载中…</Typography.Text>
        ) : detailVersion ? (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Descriptions
              column={2}
              size="small"
              bordered
              items={[
                { key: "url", label: "URL", span: 2, children: detailItem?.final_url },
                { key: "type", label: "类型", children: detailVersion.page_type },
                {
                  key: "confidence",
                  label: "置信度",
                  children: detailVersion.confidence.toFixed(2),
                },
                { key: "version", label: "版本", children: detailVersion.parser_version },
                {
                  key: "author",
                  label: "作者",
                  children: detailVersion.author ?? "-",
                },
                {
                  key: "publish",
                  label: "发布时间",
                  children: detailVersion.publish_time
                    ? dayjs(detailVersion.publish_time).format("YYYY-MM-DD HH:mm")
                    : "-",
                },
                {
                  key: "language",
                  label: "语言",
                  children: detailVersion.language ?? "-",
                },
              ]}
            />
            <div>
              <Typography.Title level={5}>正文</Typography.Title>
              <pre
                style={{
                  background: "#fafafa",
                  border: "1px solid #f0f0f0",
                  borderRadius: 4,
                  padding: 12,
                  fontSize: 12,
                  whiteSpace: "pre-wrap",
                  wordBreak: "break-all",
                  maxHeight: 360,
                  overflow: "auto",
                }}
              >
                {detailVersion.content ?? "（无正文）"}
              </pre>
            </div>
            <div>
              <Typography.Title level={5}>JSON-LD 元数据</Typography.Title>
              <pre
                style={{
                  background: "#fafafa",
                  border: "1px solid #f0f0f0",
                  borderRadius: 4,
                  padding: 12,
                  fontSize: 12,
                  maxHeight: 300,
                  overflow: "auto",
                }}
              >
                {JSON.stringify(detailVersion.metadata ?? {}, null, 2)}
              </pre>
            </div>
          </Space>
        ) : (
          <Empty description="暂无结构化内容" />
        )}
      </Drawer>

      <Modal
        title={`版本对比（页面 #${diffPageId}）`}
        open={diffPageId !== null}
        onCancel={() => setDiffPageId(null)}
        footer={null}
        width={960}
      >
        {diffLoading ? (
          <Typography.Text type="secondary">加载中…</Typography.Text>
        ) : diffVersions.length < 2 ? (
          <Empty description="该页面暂只有一个解析版本，可到解析队列发起重解析生成新版本" />
        ) : (
          <Space direction="vertical" size={12} style={{ width: "100%" }}>
            <Space>
              <Select
                style={{ width: 200 }}
                placeholder="左侧版本"
                value={diffLeft}
                onChange={setDiffLeft}
                options={diffVersions.map((v) => ({
                  value: v.parser_version,
                  label: v.parser_version,
                }))}
              />
              <Typography.Text type="secondary">VS</Typography.Text>
              <Select
                style={{ width: 200 }}
                placeholder="右侧版本"
                value={diffRight}
                onChange={setDiffRight}
                options={diffVersions.map((v) => ({
                  value: v.parser_version,
                  label: v.parser_version,
                }))}
              />
            </Space>
            <VersionDiff
              left={diffVersions.find((v) => v.parser_version === diffLeft) ?? null}
              right={diffVersions.find((v) => v.parser_version === diffRight) ?? null}
            />
          </Space>
        )}
      </Modal>
    </div>
  );
}

// ---- 双版本字段并排对比（差异字段高亮） ----

const DIFF_FIELDS: { key: keyof ContentVersion; label: string }[] = [
  { key: "title", label: "标题" },
  { key: "author", label: "作者" },
  { key: "publish_time", label: "发布时间" },
  { key: "page_type", label: "页面类型" },
  { key: "confidence", label: "置信度" },
  { key: "language", label: "语言" },
  { key: "content", label: "正文" },
];

function VersionDiff({
  left,
  right,
}: {
  left: ContentVersion | null;
  right: ContentVersion | null;
}) {
  const rows = useMemo(
    () =>
      DIFF_FIELDS.map((f) => {
        const lv = left ? String(left[f.key] ?? "") : "";
        const rv = right ? String(right[f.key] ?? "") : "";
        return { ...f, lv, rv, same: lv === rv };
      }),
    [left, right],
  );

  return (
    <Row gutter={8}>
      <Col span={12}>
        <Card size="small" title={left ? `v: ${left.parser_version}` : "-"}>
          <Space direction="vertical" style={{ width: "100%" }}>
            {rows.map((r) => (
              <div key={r.key}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {r.label}
                </Typography.Text>
                <div
                  style={{
                    background: r.same ? undefined : "#fff7e6",
                    border: r.same ? undefined : "1px solid #ffe7ba",
                    borderRadius: 4,
                    padding: "4px 8px",
                    fontSize: 12,
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-all",
                    maxHeight: r.key === "content" ? 200 : undefined,
                    overflow: "auto",
                  }}
                >
                  {r.lv || "（空）"}
                </div>
              </div>
            ))}
          </Space>
        </Card>
      </Col>
      <Col span={12}>
        <Card size="small" title={right ? `v: ${right.parser_version}` : "-"}>
          <Space direction="vertical" style={{ width: "100%" }}>
            {rows.map((r) => (
              <div key={r.key}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {r.label}
                </Typography.Text>
                <div
                  style={{
                    background: r.same ? undefined : "#fff7e6",
                    border: r.same ? undefined : "1px solid #ffe7ba",
                    borderRadius: 4,
                    padding: "4px 8px",
                    fontSize: 12,
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-all",
                    maxHeight: r.key === "content" ? 200 : undefined,
                    overflow: "auto",
                  }}
                >
                  {r.rv || "（空）"}
                </div>
              </div>
            ))}
          </Space>
        </Card>
      </Col>
    </Row>
  );
}

// ---- 页面入口：内容库 / 解析队列 Tab ----

export default function ContentsPage() {
  return (
    <Card title="解析与内容库">
      <Tabs
        items={[
          { key: "library", label: "内容库", children: <ContentLibrary /> },
          { key: "queue", label: "解析队列", children: <ParseQueuePage /> },
        ]}
      />
    </Card>
  );
}
