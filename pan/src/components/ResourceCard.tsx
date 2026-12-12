// 资源结果卡片：标题外链 + 平台徽标 + 探活角标 + 提取码一键复制 + 来源标注 + 下架入口。
import { CopyOutlined, DeleteOutlined, LinkOutlined } from "@ant-design/icons";
import { Badge, Button, Card, message, Space, Tag, Tooltip, Typography } from "antd";
import dayjs from "dayjs";

import type { PanSearchItem } from "../api";
import { ALIVE_COLORS, ALIVE_LABELS, PLATFORM_LABELS } from "../constants";

const ORIGIN_LABELS: Record<string, string> = {
  offline: "索引",
  realtime: "实时",
  both: "索引+实时",
};

export default function ResourceCard({
  item,
  onTakedown,
}: {
  item: PanSearchItem;
  onTakedown: (url: string) => void;
}) {
  const copyCode = async () => {
    if (!item.access_code) return;
    try {
      await navigator.clipboard.writeText(item.access_code);
      message.success("提取码已复制");
    } catch {
      message.error("复制失败，请手动复制");
    }
  };

  const aliveTag = (
    <Tag color={ALIVE_COLORS[item.alive_status] ?? "default"}>
      {ALIVE_LABELS[item.alive_status] ?? item.alive_status}
    </Tag>
  );

  return (
    <Card size="small" style={{ marginBottom: 12 }} styles={{ body: { padding: "12px 16px" } }}>
      <Space direction="vertical" size={6} style={{ display: "flex" }}>
        <Space align="start" style={{ justifyContent: "space-between", width: "100%" }}>
          <Typography.Link
            href={item.share_url}
            target="_blank"
            rel="noreferrer"
            strong
            style={{ fontSize: 15 }}
          >
            {item.title} <LinkOutlined />
          </Typography.Link>
          {item.alive_status === "alive" ? (
            <Badge status="success" text={aliveTag} />
          ) : (
            aliveTag
          )}
        </Space>
        <Space wrap size={6}>
          <Tag color="blue">{PLATFORM_LABELS[item.platform] ?? item.platform}</Tag>
          <Tag>{item.category}</Tag>
          {item.access_code && (
            <Tooltip title="点击复制提取码">
              <Tag
                color="gold"
                style={{ cursor: "pointer" }}
                onClick={() => void copyCode()}
                icon={<CopyOutlined />}
              >
                提取码 {item.access_code}
              </Tag>
            </Tooltip>
          )}
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {item.source_count} 个来源 · {ORIGIN_LABELS[item.origin] ?? item.origin}
            {item.publish_time ? ` · ${dayjs(item.publish_time).format("YYYY-MM-DD")}` : ""}
          </Typography.Text>
          <Button
            size="small"
            type="text"
            danger
            icon={<DeleteOutlined />}
            onClick={() => onTakedown(item.share_url)}
          >
            下架
          </Button>
        </Space>
      </Space>
    </Card>
  );
}