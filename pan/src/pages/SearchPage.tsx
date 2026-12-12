// 搜索首页：搜索框 + 平台 chips + 分类 Tab + 结果卡片流；未搜索时展示索引统计。
import { SearchOutlined } from "@ant-design/icons";
import { Card, Col, Empty, Input, Row, Space, Spin, Statistic, Tabs, Tag, Typography } from "antd";
import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { fetchPanStats, searchPan, type PanSearchResult, type PanStats } from "../api";
import ResourceCard from "../components/ResourceCard";
import TakedownModal from "../components/TakedownModal";
import { CATEGORIES, PLATFORM_CHIPS, PLATFORM_LABELS } from "../constants";

export default function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [query, setQuery] = useState(searchParams.get("q") ?? "");
  const [platform, setPlatform] = useState<string | undefined>(
    searchParams.get("platform") ?? undefined,
  );
  const [category, setCategory] = useState<string>("全部");
  const [result, setResult] = useState<PanSearchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [stats, setStats] = useState<PanStats | null>(null);
  const [takedownUrl, setTakedownUrl] = useState<string | null>(null);

  const doSearch = useCallback(
    async (q: string, pf: string | undefined, cat: string) => {
      if (!q.trim()) return;
      setLoading(true);
      try {
        const data = await searchPan({
          q: q.trim(),
          platform: pf,
          category: cat === "全部" ? undefined : cat,
        });
        setResult(data);
      } catch {
        // 错误提示由拦截器统一弹出
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    void fetchPanStats()
      .then(setStats)
      .catch(() => undefined);
    const q = searchParams.get("q");
    if (q) void doSearch(q, searchParams.get("platform") ?? undefined, "全部");
    // 仅初始化时按 URL 参数自动搜索一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSearch = (q: string) => {
    setQuery(q);
    const params: Record<string, string> = {};
    if (q.trim()) params.q = q.trim();
    if (platform) params.platform = platform;
    setSearchParams(params, { replace: true });
    void doSearch(q, platform, category);
  };

  const handlePlatform = (pf: string) => {
    const next = platform === pf ? undefined : pf;
    setPlatform(next);
    if (query.trim()) {
      const params: Record<string, string> = { q: query.trim() };
      if (next) params.platform = next;
      setSearchParams(params, { replace: true });
      void doSearch(query, next, category);
    }
  };

  const handleCategory = (cat: string) => {
    setCategory(cat);
    if (query.trim()) void doSearch(query, platform, cat);
  };

  return (
    <Space direction="vertical" size={16} style={{ display: "flex" }}>
      <Card>
        <Space direction="vertical" size={12} style={{ display: "flex" }}>
          <Input.Search
            size="large"
            allowClear
            placeholder="搜索网盘资源，如：流浪地球 / Python 课程 / 三体 电子书"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onSearch={handleSearch}
            enterButton={
              <Space size={4}>
                <SearchOutlined /> 搜索
              </Space>
            }
            loading={loading}
          />
          <Space wrap size={6}>
            {PLATFORM_CHIPS.map((pf) => (
              <Tag.CheckableTag
                key={pf}
                checked={platform === pf}
                onChange={() => handlePlatform(pf)}
                style={{ border: "1px solid #d9d9d9", borderRadius: 12, paddingInline: 10 }}
              >
                {PLATFORM_LABELS[pf] ?? pf}
              </Tag.CheckableTag>
            ))}
          </Space>
          <Tabs
            activeKey={category}
            onChange={handleCategory}
            items={CATEGORIES.map((c) => ({ key: c, label: c }))}
            tabBarStyle={{ marginBottom: 0 }}
          />
        </Space>
      </Card>
      {result === null && !loading && (
        <Card>
          {stats ? (
            <Row gutter={16}>
              <Col span={8}>
                <Statistic title="索引资源" value={stats.total} />
              </Col>
              <Col span={8}>
                <Statistic title="探活有效" value={stats.alive} />
              </Col>
              <Col span={8}>
                <Statistic title="今日新增" value={stats.today_new} />
              </Col>
            </Row>
          ) : (
            <Spin />
          )}
          <Typography.Paragraph type="secondary" style={{ marginTop: 16, marginBottom: 0 }}>
            输入关键词开始搜索。结果来自公开网络索引与实时聚合，点击标题跳转网盘官方分享页；
            「有效」表示最近探活通过，「未验证」请以官方页面为准。
          </Typography.Paragraph>
        </Card>
      )}
      {result !== null && (
        <div>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            命中 {result.total} 条{result.cached ? "（缓存）" : ""}
            {result.realtime_used ? " · 含实时聚合" : ""}
          </Typography.Text>
          <div style={{ marginTop: 8 }}>
            {result.items.length === 0 ? (
              <Empty description="未找到相关资源，换个关键词试试" />
            ) : (
              result.items.map((item) => (
                <ResourceCard
                  key={`${item.id ?? "rt"}-${item.share_url}`}
                  item={item}
                  onTakedown={setTakedownUrl}
                />
              ))
            )}
          </div>
        </div>
      )}
      <TakedownModal
        open={takedownUrl !== null}
        initialUrl={takedownUrl ?? undefined}
        onClose={() => setTakedownUrl(null)}
      />
    </Space>
  );
}