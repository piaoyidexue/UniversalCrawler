// 每日更新页：最新入库资源流（排除已封锁与探活失效）。
import { ReloadOutlined } from "@ant-design/icons";
import { Button, Card, Empty, Space, Spin, Typography } from "antd";
import { useCallback, useEffect, useState } from "react";

import { fetchPanDaily, type PanSearchItem } from "../api";
import ResourceCard from "../components/ResourceCard";
import TakedownModal from "../components/TakedownModal";

export default function DailyPage() {
  const [items, setItems] = useState<PanSearchItem[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [takedownUrl, setTakedownUrl] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      setItems(await fetchPanDaily(50));
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <Card
      title="每日更新 · 最新收录"
      extra={
        <Button size="small" icon={<ReloadOutlined />} loading={loading} onClick={() => void refresh()}>
          刷新
        </Button>
      }
    >
      <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
        按首次收录时间倒序展示最新 50 条资源；已下架与探活失效的链接不再展示。
      </Typography.Paragraph>
      {items === null ? (
        <Space style={{ display: "flex", justifyContent: "center", padding: 40 }}>
          <Spin />
        </Space>
      ) : items.length === 0 ? (
        <Empty description="暂无收录资源" />
      ) : (
        items.map((item) => (
          <ResourceCard
            key={`${item.id ?? "rt"}-${item.share_url}`}
            item={item}
            onTakedown={setTakedownUrl}
          />
        ))
      )}
      <TakedownModal
        open={takedownUrl !== null}
        initialUrl={takedownUrl ?? undefined}
        onClose={() => setTakedownUrl(null)}
      />
    </Card>
  );
}