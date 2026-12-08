// 网页快照详情弹窗：元信息 + 链接图谱 + 原始 HTML 双模式安全预览（沙盒/源码）。
// 沙盒预览使用 <iframe sandbox="" srcDoc>：不授予任何权限，恶意脚本/表单/弹窗完全阻断，
// 且 opaque origin 无法访问父页面 Cookie/Storage。
import {
  Alert,
  Button,
  Descriptions,
  Empty,
  message,
  Modal,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import hljs from "highlight.js/lib/core";
import xmlLang from "highlight.js/lib/languages/xml";
import { useEffect, useMemo, useState } from "react";

import client from "../api/client";
import type { PageDetail, PageRawResponse, ReparseResponse } from "../api/types";

hljs.registerLanguage("xml", xmlLang);

interface PageDetailModalProps {
  pageId: number | null;
  onClose: () => void;
}

// 源码视图渲染上限：超过则截断显示，避免超大 HTML 卡死浏览器
const MAX_SOURCE_RENDER = 1024 * 1024;

export default function PageDetailModal({ pageId, onClose }: PageDetailModalProps) {
  const [detail, setDetail] = useState<PageDetail | null>(null);
  const [raw, setRaw] = useState<PageRawResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [rawError, setRawError] = useState<string | null>(null);

  useEffect(() => {
    if (pageId === null) return;
    setLoading(true);
    setDetail(null);
    setRaw(null);
    setRawError(null);
    Promise.all([
      client.get<PageDetail>(`/api/v1/pages/${pageId}`),
      client
        .get<PageRawResponse>(`/api/v1/pages/${pageId}/raw`)
        .then((resp) => {
          setRaw(resp.data);
          return resp;
        })
        .catch((err) => {
          // 413 超限 / 404 未存储等：不阻断详情展示
          setRawError(err?.response?.data?.message ?? "原始快照不可用");
        }),
    ])
      .then(([detailResp]) => setDetail(detailResp.data))
      .catch(() => {
        // 错误提示由拦截器统一弹出
      })
      .finally(() => setLoading(false));
  }, [pageId]);

  const handleDownload = async () => {
    if (pageId === null) return;
    try {
      const resp = await client.get(`/api/v1/pages/${pageId}/raw/download`, {
        responseType: "blob",
      });
      const url = URL.createObjectURL(resp.data as Blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `page_${pageId}_raw.html.gz`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      // 错误提示由拦截器统一弹出
    }
  };

  const handleReparse = async () => {
    if (pageId === null) return;
    try {
      const { data } = await client.post<ReparseResponse>(
        "/api/v1/contents/parse-tasks/reparse",
        { page_ids: [pageId] },
      );
      message.success(
        `已触发重解析（${data.parser_version}），共 ${data.created_count} 条进入解析队列`,
      );
    } catch {
      // 错误提示由拦截器统一弹出
    }
  };

  const previewTabs = [
    {
      key: "sandbox",
      label: "沙盒预览",
      children:
        raw && raw.text ? (
          <iframe
            title="sandbox-preview"
            // 空 sandbox = 全部权限禁止：无脚本执行、无表单提交、无弹窗、无同源
            sandbox=""
            srcDoc={raw.text}
            style={{
              width: "100%",
              height: 480,
              border: "1px solid #d9d9d9",
              borderRadius: 4,
              background: "#fff",
            }}
          />
        ) : (
          <Empty description={rawError ?? "原始快照不可用"} style={{ padding: 80 }} />
        ),
    },
    {
      key: "source",
      label: "源码视图",
      children: raw && raw.text ? <SourceView text={raw.text} /> : (
        <Empty description={rawError ?? "原始快照不可用"} style={{ padding: 80 }} />
      ),
    },
  ];

  return (
    <Modal
      title={pageId !== null ? `页面快照 #${pageId}` : "页面快照"}
      open={pageId !== null}
      onCancel={onClose}
      width={1000}
      footer={
        <Space>
          <Button onClick={handleDownload}>下载原始 .html.gz</Button>
          <Button type="primary" onClick={handleReparse}>
            立即触发重解析
          </Button>
          <Button onClick={onClose}>关闭</Button>
        </Space>
      }
    >
      {loading || !detail ? (
        <div style={{ display: "flex", justifyContent: "center", padding: 60 }}>
          <Spin size="large" />
        </div>
      ) : (
        <Space direction="vertical" size={16} style={{ width: "100%" }}>
          <Descriptions
            size="small"
            bordered
            column={2}
            items={[
              {
                key: "url",
                label: "原始 URL",
                span: 2,
                children: (
                  <Typography.Text style={{ fontSize: 12, wordBreak: "break-all" }}>
                    {detail.url}
                  </Typography.Text>
                ),
              },
              {
                key: "final_url",
                label: "最终 URL",
                span: 2,
                children: (
                  <Typography.Text style={{ fontSize: 12, wordBreak: "break-all" }}>
                    {detail.final_url}
                  </Typography.Text>
                ),
              },
              {
                key: "hash",
                label: "SHA-256",
                children: detail.content_hash ? (
                  <Tooltip title={detail.content_hash}>
                    <Typography.Text copyable style={{ fontSize: 12 }}>
                      {detail.content_hash.slice(0, 16)}…
                    </Typography.Text>
                  </Tooltip>
                ) : (
                  "-"
                ),
              },
              {
                key: "status",
                label: "状态码 / 方式",
                children: (
                  <Space>
                    <Tag color={detail.status_code && detail.status_code >= 400 ? "red" : "green"}>
                      {detail.status_code ?? "-"}
                    </Tag>
                    <Tag>{detail.fetch_method ?? "-"}</Tag>
                  </Space>
                ),
              },
              {
                key: "storage",
                label: "CAS Object Key",
                span: 2,
                children: detail.raw_storage_key ? (
                  <Typography.Text copyable style={{ fontSize: 12 }}>
                    {detail.raw_storage_key}
                  </Typography.Text>
                ) : (
                  <Typography.Text type="secondary">未保存原始快照</Typography.Text>
                ),
              },
              {
                key: "sizes",
                label: "体积",
                children: (
                  <Typography.Text style={{ fontSize: 12 }}>
                    原始 {detail.content_length !== null ? `${(detail.content_length / 1024).toFixed(1)} KB` : "-"}
                    ／ 压缩方式 {detail.compression}
                  </Typography.Text>
                ),
              },
              {
                key: "fetched",
                label: "采集时间",
                children: (
                  <Typography.Text style={{ fontSize: 12 }}>
                    {detail.fetched_at}
                  </Typography.Text>
                ),
              },
            ]}
          />

          <Tabs
            items={[
              {
                key: "preview",
                label: "原始 HTML 预览",
                children: <Tabs tabPosition="top" items={previewTabs} />,
              },
              {
                key: "headers",
                label: `响应头（${Object.keys(detail.response_headers).length}）`,
                children: (
                  <pre
                    style={{
                      background: "#fafafa",
                      border: "1px solid #f0f0f0",
                      borderRadius: 4,
                      padding: 12,
                      fontSize: 12,
                      maxHeight: 360,
                      overflow: "auto",
                    }}
                  >
                    {JSON.stringify(detail.response_headers, null, 2)}
                  </pre>
                ),
              },
              {
                key: "links",
                label: `出链（${detail.out_links.length}）`,
                children: (
                  <Table
                    rowKey={(row) => `${row.url}-${row.anchor_text ?? ""}`}
                    size="small"
                    dataSource={detail.out_links}
                    pagination={{ pageSize: 10, hideOnSinglePage: true }}
                    columns={[
                      {
                        title: "链接 URL",
                        dataIndex: "url",
                        ellipsis: true,
                        render: (url: string) => (
                          <Typography.Text style={{ fontSize: 12 }}>{url}</Typography.Text>
                        ),
                      },
                      {
                        title: "锚文本",
                        dataIndex: "anchor_text",
                        width: 200,
                        ellipsis: true,
                        render: (text: string | null) => text ?? "-",
                      },
                      {
                        title: "已抓取",
                        dataIndex: "page_id",
                        width: 80,
                        render: (id: number | null) =>
                          id !== null ? <Tag color="green">是</Tag> : <Tag>否</Tag>,
                      },
                    ]}
                  />
                ),
              },
            ]}
          />
        </Space>
      )}
    </Modal>
  );
}

// ---- 源码视图：行号 + highlight.js XML 高亮 ----

function SourceView({ text }: { text: string }) {
  const truncated = text.length > MAX_SOURCE_RENDER;
  const body = truncated ? text.slice(0, MAX_SOURCE_RENDER) : text;

  const highlighted = useMemo(
    () => hljs.highlight(body, { language: "xml" }).value,
    [body],
  );
  const lines = highlighted.split("\n");

  return (
    <div>
      {truncated && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 8 }}
          message={`源码共 ${(text.length / 1024).toFixed(0)} KB，超过预览上限，仅显示前 1 MB；完整内容请使用下载按钮获取`}
        />
      )}
      <div
        style={{
          maxHeight: 480,
          overflow: "auto",
          background: "#fafafa",
          border: "1px solid #f0f0f0",
          borderRadius: 4,
          fontFamily: "Consolas, 'Courier New', monospace",
          fontSize: 12,
          lineHeight: 1.6,
        }}
      >
        {lines.map((line, i) => (
          <div key={i} style={{ display: "flex" }}>
            <span
              style={{
                flex: "none",
                width: 48,
                textAlign: "right",
                paddingRight: 12,
                color: "#bfbfbf",
                userSelect: "none",
                background: "#f5f5f5",
              }}
            >
              {i + 1}
            </span>
            <code
              style={{ paddingLeft: 12, whiteSpace: "pre-wrap", wordBreak: "break-all" }}
              // hljs 输出的是受信的高亮 HTML（输入已按 XML 转义）
              dangerouslySetInnerHTML={{ __html: line || "&nbsp;" }}
            />
          </div>
        ))}
      </div>
    </div>
  );
}
