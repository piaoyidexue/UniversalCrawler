// 志愿填报数据页：同步控制（立即同步/定期更新/同步历史）+ 六域业务数据浏览。
// overview 每 10 秒静默刷新；立即同步在运行中会被后端 409 拦截（拦截器统一 Toast）。
import {
  DatabaseOutlined,
  ReloadOutlined,
  SearchOutlined,
  SyncOutlined,
} from "@ant-design/icons";
import {
  Badge,
  Button,
  Card,
  Col,
  Divider,
  Empty,
  Input,
  InputNumber,
  message,
  Row,
  Select,
  Space,
  Statistic,
  Switch,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import type { ColumnsType, TablePaginationConfig } from "antd/es/table";
import dayjs from "dayjs";
import { useCallback, useEffect, useState } from "react";

import {
  fetchGaokaoCollegeSpecials,
  fetchGaokaoColleges,
  fetchGaokaoOverview,
  fetchGaokaoScoreProvinces,
  fetchGaokaoScoreSections,
  fetchGaokaoScoreSpecials,
  fetchGaokaoSpecials,
  fetchGaokaoSyncJobs,
  triggerGaokaoSync,
  updateGaokaoSyncConfig,
} from "../api/gaokao";
import {
  fetchPolicyDocuments,
  fetchPolicyRules,
  fetchPolicySources,
  triggerPolicySync,
} from "../api/advisor";
import type {
  GaokaoOverview,
  GaokaoSyncConfig,
  GaokaoSyncJob,
  PageResponse,
  PolicySource,
} from "../api/types";

const REFRESH_INTERVAL_MS = 10_000;
const { Text } = Typography;

const JOB_STATUS_COLORS: Record<string, string> = {
  running: "processing",
  success: "success",
  failed: "error",
};
const JOB_STATUS_LABELS: Record<string, string> = {
  running: "同步中",
  success: "成功",
  failed: "失败",
};

// ---- 六域元信息 ----

interface DomainMeta {
  tab: string;
  title: string;
  statsLabel: string;
  description: string;
}

const DOMAIN_META: Record<string, DomainMeta> = {
  college: {
    tab: "院校库",
    title: "院校维表",
    statsLabel: "院校库",
    description: "来源：school/lists（985/211/双一流、学科实力）",
  },
  special: {
    tab: "专业库",
    title: "专业维表",
    statsLabel: "专业库",
    description: "来源：院校专业目录聚合",
  },
  college_special: {
    tab: "院校专业",
    title: "院校专业目录",
    statsLabel: "院校专业",
    description: "来源：pc_special.json（学科评估/软科/特色专业）",
  },
  score_special: {
    tab: "专业分数线",
    title: "专业分数线",
    statsLabel: "专业分数线",
    description: "来源：score/special（含选科要求）",
  },
  score_province: {
    tab: "院校投档线",
    title: "院校投档线",
    statsLabel: "院校投档线",
    description: "来源：score/province",
  },
  score_section: {
    tab: "一分一段",
    title: "一分一段表",
    statsLabel: "一分一段",
    description: "来源：section2021（分数段/位次/等位分）",
  },
};

const DOMAIN_ORDER = [
  "college",
  "special",
  "college_special",
  "score_special",
  "score_province",
  "score_section",
];

// 政策六类规则中文名与 gk_news 文档类型（与后端 constants 对齐）
const POLICY_TYPE_NAMES: Record<string, string> = {
  subject_requirement: "选科要求",
  batch_rule: "批次志愿",
  major_restriction: "专业限制",
  admission_rule: "录取规则",
  bonus_policy: "加分政策",
  special_program: "专项计划",
};

const POLICY_NEWS_TYPE_NAMES: Record<string, string> = {
  "68000": "招生简章",
  "68002": "本科招生章程",
  "68009": "招生计划",
  "68016": "招生政策",
};

// ---- 通用数据浏览表格 ----
// 筛选值内聚在组件内：renderFilters(filters, setFilter) 渲染输入控件，
// 查询/重置按钮统一由组件提供，点击后重新拉取第一页。

type RowRecord = Record<string, unknown>;

interface DataBrowserProps {
  title: string;
  description: string;
  columns: ColumnsType<RowRecord>;
  fetchFn: (params: Record<string, unknown>) => Promise<PageResponse<unknown>>;
  renderFilters: (
    filters: RowRecord,
    setFilter: (key: string, value: unknown) => void,
  ) => React.ReactNode;
}

function DataBrowser({
  title,
  description,
  columns,
  fetchFn,
  renderFilters,
}: DataBrowserProps) {
  const [items, setItems] = useState<RowRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [loading, setLoading] = useState(false);
  const [filters, setFilters] = useState<RowRecord>({});

  const load = useCallback(
    async (p: number, ps: number, filtersNow: RowRecord) => {
      setLoading(true);
      try {
        const params: RowRecord = { page: p, page_size: ps };
        for (const [key, value] of Object.entries(filtersNow)) {
          if (value !== undefined && value !== null && value !== "") {
            params[key] = value;
          }
        }
        const resp = (await fetchFn(params)) as unknown as PageResponse<RowRecord>;
        setItems(resp.items);
        setTotal(resp.total);
      } catch {
        // 错误提示由拦截器统一弹出
      } finally {
        setLoading(false);
      }
    },
    [fetchFn],
  );

  useEffect(() => {
    load(1, pageSize, {});
  }, [load, pageSize]);

  const setFilter = (key: string, value: unknown) =>
    setFilters((prev) => ({ ...prev, [key]: value }));

  const handleSearch = () => {
    setPage(1);
    load(1, pageSize, filters);
  };

  const handleReset = () => {
    setFilters({});
    setPage(1);
    load(1, pageSize, {});
  };

  const handleTableChange = (pagination: TablePaginationConfig) => {
    const nextPage = pagination.current ?? 1;
    const nextSize = pagination.pageSize ?? 20;
    setPage(nextPage);
    setPageSize(nextSize);
    load(nextPage, nextSize, filters);
  };

  return (
    <Card
      title={
        <Space>
          <DatabaseOutlined />
          {title}
          <Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>
            {description}
          </Text>
        </Space>
      }
    >
      <Space style={{ marginBottom: 16 }} wrap>
        {renderFilters(filters, setFilter)}
        <Button type="primary" icon={<SearchOutlined />} onClick={handleSearch}>
          查询
        </Button>
        <Button icon={<ReloadOutlined />} onClick={handleReset}>
          重置
        </Button>
      </Space>
      <Table<RowRecord>
        rowKey="id"
        size="small"
        loading={loading}
        columns={columns}
        dataSource={items}
        scroll={{ x: "max-content" }}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 条`,
        }}
        onChange={handleTableChange}
        locale={{ emptyText: <Empty description="暂无数据，请先执行同步" /> }}
      />
    </Card>
  );
}

// ---- 各域列定义 ----

const COLLEGE_COLUMNS: ColumnsType<RowRecord> = [
  { title: "school_id", dataIndex: "school_id", width: 90 },
  { title: "院校名称", dataIndex: "name", width: 220, fixed: "left" },
  { title: "省份", dataIndex: "province_name", width: 80 },
  { title: "城市", dataIndex: "city_name", width: 90 },
  { title: "层次", dataIndex: "level_name", width: 70 },
  { title: "类型", dataIndex: "type_name", width: 80 },
  { title: "性质", dataIndex: "nature_name", width: 70 },
  {
    title: "标签",
    dataIndex: "f985",
    width: 150,
    render: (_: unknown, row) => (
      <Space size={4}>
        {row.f985 ? <Tag color="red">985</Tag> : null}
        {row.f211 ? <Tag color="orange">211</Tag> : null}
        {row.dual_class_name ? <Tag color="blue">{String(row.dual_class_name)}</Tag> : null}
      </Space>
    ),
  },
  { title: "主管部门", dataIndex: "belong", width: 110 },
  { title: "博士点", dataIndex: "num_doctor", width: 80 },
  { title: "硕士点", dataIndex: "num_master", width: 80 },
];

const SPECIAL_COLUMNS: ColumnsType<RowRecord> = [
  { title: "special_id", dataIndex: "special_id", width: 100 },
  { title: "专业名称", dataIndex: "name", width: 240 },
  { title: "门类", dataIndex: "level2_name", width: 100 },
  { title: "专业类", dataIndex: "level3_name", width: 120 },
  { title: "专业类代码", dataIndex: "code", width: 100 },
];

const COLLEGE_SPECIAL_COLUMNS: ColumnsType<RowRecord> = [
  { title: "school_id", dataIndex: "school_id", width: 90 },
  { title: "special_id", dataIndex: "special_id", width: 90 },
  { title: "专业名称", dataIndex: "special_name", width: 220, fixed: "left" },
  { title: "专业类", dataIndex: "level3_name", width: 110 },
  { title: "门类", dataIndex: "level2_name", width: 90 },
  { title: "学制", dataIndex: "limit_year", width: 70 },
  { title: "年份", dataIndex: "year", width: 70 },
  {
    title: "特色/一流",
    dataIndex: "nation_feature",
    width: 150,
    render: (_: unknown, row) => (
      <Space size={4}>
        {row.nation_feature === "1" ? <Tag color="gold">国家级特色</Tag> : null}
        {row.nation_first_class === "1" ? <Tag color="geekblue">国家一流</Tag> : null}
      </Space>
    ),
  },
  { title: "学科评估", dataIndex: "xueke_rank_score", width: 90 },
  { title: "软科等级", dataIndex: "ruanke_level", width: 90 },
];

const SCORE_SPECIAL_COLUMNS: ColumnsType<RowRecord> = [
  { title: "school_id", dataIndex: "school_id", width: 90 },
  { title: "专业名称", dataIndex: "spname", width: 260, fixed: "left" },
  { title: "省份", dataIndex: "local_province_name", width: 80 },
  { title: "科类", dataIndex: "local_type_name", width: 80 },
  { title: "批次", dataIndex: "local_batch_name", width: 110 },
  { title: "年份", dataIndex: "year", width: 70 },
  { title: "平均分", dataIndex: "average", width: 80 },
  { title: "最低分", dataIndex: "min", width: 80 },
  { title: "最低位次", dataIndex: "min_section", width: 90 },
  {
    title: "选科要求",
    dataIndex: "sg_info",
    width: 200,
    render: (v: unknown) => (v ? <Tooltip title={String(v)}>{String(v)}</Tooltip> : "-"),
  },
  { title: "招生类型", dataIndex: "zslx_name", width: 120 },
];

const SCORE_PROVINCE_COLUMNS: ColumnsType<RowRecord> = [
  { title: "school_id", dataIndex: "school_id", width: 90 },
  { title: "院校名称", dataIndex: "name", width: 220, fixed: "left" },
  { title: "省份", dataIndex: "local_province_name", width: 80 },
  { title: "科类", dataIndex: "local_type_name", width: 80 },
  { title: "批次", dataIndex: "local_batch_name", width: 110 },
  { title: "年份", dataIndex: "year", width: 70 },
  { title: "最低分", dataIndex: "min", width: 80 },
  { title: "投档线", dataIndex: "filing", width: 80 },
  { title: "省控线", dataIndex: "proscore", width: 80 },
  { title: "线差", dataIndex: "diff", width: 70 },
  { title: "最低位次", dataIndex: "min_section", width: 90 },
  { title: "选科", dataIndex: "sg_info", width: 130 },
  { title: "招生类型", dataIndex: "zslx_name", width: 110 },
];

const SECTION_COLUMNS: ColumnsType<RowRecord> = [
  { title: "省份", dataIndex: "province_id", width: 70 },
  { title: "年份", dataIndex: "year", width: 70 },
  { title: "科类", dataIndex: "type_id", width: 70 },
  { title: "层次", dataIndex: "level_id", width: 70 },
  { title: "批次", dataIndex: "batch_name", width: 100 },
  { title: "分数段", dataIndex: "score", width: 90 },
  { title: "本段人数", dataIndex: "num", width: 90 },
  { title: "累计人数", dataIndex: "total", width: 90 },
  { title: "位次区间", dataIndex: "rank_range", width: 90 },
  { title: "省控线", dataIndex: "controlscore", width: 80 },
];

// ---- 各域浏览器（筛选控件 + DataBrowser）----

function CollegeBrowser({ title, description }: { title: string; description: string }) {
  return (
    <DataBrowser
      title={title}
      description={description}
      columns={COLLEGE_COLUMNS}
      fetchFn={(params) => fetchGaokaoColleges(params as never)}
      renderFilters={(filters, set) => (
        <>
          <Input
            allowClear
            placeholder="院校名称关键词"
            style={{ width: 180 }}
            value={(filters.keyword as string) ?? ""}
            onChange={(e) => set("keyword", e.target.value || undefined)}
          />
          <Input
            allowClear
            placeholder="省份（如 河北）"
            style={{ width: 140 }}
            value={(filters.province as string) ?? ""}
            onChange={(e) => set("province", e.target.value || undefined)}
          />
        </>
      )}
    />
  );
}

function SpecialBrowser({ title, description }: { title: string; description: string }) {
  return (
    <DataBrowser
      title={title}
      description={description}
      columns={SPECIAL_COLUMNS}
      fetchFn={(params) => fetchGaokaoSpecials(params as never)}
      renderFilters={(filters, set) => (
        <Input
          allowClear
          placeholder="专业名称关键词"
          style={{ width: 180 }}
          value={(filters.keyword as string) ?? ""}
          onChange={(e) => set("keyword", e.target.value || undefined)}
        />
      )}
    />
  );
}

function CollegeSpecialBrowser({ title, description }: { title: string; description: string }) {
  return (
    <DataBrowser
      title={title}
      description={description}
      columns={COLLEGE_SPECIAL_COLUMNS}
      fetchFn={(params) => fetchGaokaoCollegeSpecials(params as never)}
      renderFilters={(filters, set) => (
        <>
          <InputNumber
            placeholder="school_id"
            style={{ width: 120 }}
            value={(filters.school_id as number) ?? undefined}
            onChange={(v) => set("school_id", v ?? undefined)}
          />
          <Input
            allowClear
            placeholder="专业名称关键词"
            style={{ width: 180 }}
            value={(filters.keyword as string) ?? ""}
            onChange={(e) => set("keyword", e.target.value || undefined)}
          />
        </>
      )}
    />
  );
}

function ScoreSpecialBrowser({ title, description }: { title: string; description: string }) {
  return (
    <DataBrowser
      title={title}
      description={description}
      columns={SCORE_SPECIAL_COLUMNS}
      fetchFn={(params) => fetchGaokaoScoreSpecials(params as never)}
      renderFilters={(filters, set) => (
        <>
          <Input
            allowClear
            placeholder="招生省份（如 河北）"
            style={{ width: 150 }}
            value={(filters.province as string) ?? ""}
            onChange={(e) => set("province", e.target.value || undefined)}
          />
          <InputNumber
            placeholder="年份（如 2026）"
            style={{ width: 130 }}
            value={(filters.year as number) ?? undefined}
            onChange={(v) => set("year", v ?? undefined)}
          />
          <Input
            allowClear
            placeholder="专业名称关键词"
            style={{ width: 180 }}
            value={(filters.keyword as string) ?? ""}
            onChange={(e) => set("keyword", e.target.value || undefined)}
          />
        </>
      )}
    />
  );
}

function ScoreProvinceBrowser({ title, description }: { title: string; description: string }) {
  return (
    <DataBrowser
      title={title}
      description={description}
      columns={SCORE_PROVINCE_COLUMNS}
      fetchFn={(params) => fetchGaokaoScoreProvinces(params as never)}
      renderFilters={(filters, set) => (
        <>
          <Input
            allowClear
            placeholder="招生省份（如 河北）"
            style={{ width: 150 }}
            value={(filters.province as string) ?? ""}
            onChange={(e) => set("province", e.target.value || undefined)}
          />
          <InputNumber
            placeholder="年份（如 2023）"
            style={{ width: 130 }}
            value={(filters.year as number) ?? undefined}
            onChange={(v) => set("year", v ?? undefined)}
          />
          <Input
            allowClear
            placeholder="院校名称关键词"
            style={{ width: 180 }}
            value={(filters.keyword as string) ?? ""}
            onChange={(e) => set("keyword", e.target.value || undefined)}
          />
        </>
      )}
    />
  );
}

function SectionBrowser({ title, description }: { title: string; description: string }) {
  return (
    <DataBrowser
      title={title}
      description={description}
      columns={SECTION_COLUMNS}
      fetchFn={(params) => fetchGaokaoScoreSections(params as never)}
      renderFilters={(filters, set) => (
        <>
          <InputNumber
            placeholder="省份 id（河北 13）"
            style={{ width: 150 }}
            value={(filters.province_id as number) ?? undefined}
            onChange={(v) => set("province_id", v ?? undefined)}
          />
          <InputNumber
            placeholder="年份"
            style={{ width: 100 }}
            value={(filters.year as number) ?? undefined}
            onChange={(v) => set("year", v ?? undefined)}
          />
          <InputNumber
            placeholder="科类 id"
            style={{ width: 100 }}
            value={(filters.type_id as number) ?? undefined}
            onChange={(v) => set("type_id", v ?? undefined)}
          />
          <InputNumber
            placeholder="层次 id"
            style={{ width: 100 }}
            value={(filters.level_id as number) ?? undefined}
            onChange={(v) => set("level_id", v ?? undefined)}
          />
        </>
      )}
    />
  );
}

// ---- 招生政策 Tab（规则/文档浏览 + 手动触发存量解析）----

const POLICY_RULE_COLUMNS: ColumnsType<RowRecord> = [
  { title: "id", dataIndex: "id", width: 70 },
  { title: "school_id", dataIndex: "school_id", width: 90 },
  {
    title: "规则类型",
    dataIndex: "policy_type",
    width: 110,
    render: (v: string) => <Tag color="geekblue">{POLICY_TYPE_NAMES[v] ?? v}</Tag>,
  },
  { title: "规则键", dataIndex: "rule_key", width: 150, ellipsis: true },
  { title: "生效年", dataIndex: "effective_year", width: 80 },
  {
    title: "置信度",
    dataIndex: "confidence",
    width: 80,
    render: (v: unknown) => (v == null ? "-" : Number(v).toFixed(2)),
  },
  {
    title: "原文引用（quote）",
    dataIndex: "rule_content",
    ellipsis: true,
    render: (content: Record<string, unknown>) => {
      const quote = (content?.quote as string) || null;
      return quote ? <Tooltip title={quote}>{quote}</Tooltip> : "-";
    },
  },
];

const POLICY_DOC_COLUMNS: ColumnsType<RowRecord> = [
  { title: "id", dataIndex: "id", width: 70 },
  { title: "标题", dataIndex: "title", width: 320, fixed: "left", ellipsis: true },
  { title: "school_id", dataIndex: "school_id", width: 90 },
  {
    title: "文档类型",
    dataIndex: "news_type",
    width: 120,
    render: (v: string | null) => (v ? <Tag>{POLICY_NEWS_TYPE_NAMES[v] ?? v}</Tag> : "-"),
  },
  { title: "生效年", dataIndex: "effective_year", width: 80 },
  {
    title: "发布日期",
    dataIndex: "publish_date",
    width: 110,
    render: (v: string | null) => (v ? dayjs(v).format("YYYY-MM-DD") : "-"),
  },
  { title: "溯源页", dataIndex: "origin_page_id", width: 90 },
];

function PolicyBrowser() {
  const [syncing, setSyncing] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [sources, setSources] = useState<PolicySource[]>([]);

  useEffect(() => {
    fetchPolicySources().then(setSources).catch(() => undefined);
  }, []);

  const handleSync = async () => {
    setSyncing(true);
    try {
      await triggerPolicySync();
      message.success("存量政策解析已启动，后台执行中（完成后点击刷新浏览）");
    } catch {
      // 拦截器统一提示（含 409 已在运行）
    } finally {
      setSyncing(false);
    }
  };

  return (
    <>
      <Card size="small">
        <Space wrap split={<Divider type="vertical" />}>
          <Text type="secondary">
            政策来源目录 <Text strong>{sources.length}</Text> 条（国家级 + 31 省考试院）
          </Text>
          <Button
            type="primary"
            size="small"
            icon={<SyncOutlined />}
            loading={syncing}
            onClick={handleSync}
          >
            触发存量解析
          </Button>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => setRefreshKey((key) => key + 1)}
          >
            刷新浏览
          </Button>
        </Space>
      </Card>
      <Tabs
        size="small"
        items={[
          {
            key: "rules",
            label: "规则浏览",
            children: (
              <DataBrowser
                key={`rules-${refreshKey}`}
                title="结构化政策规则"
                description="六类规则 + 原文引用（quote 可追溯 source_document_id）"
                columns={POLICY_RULE_COLUMNS}
                fetchFn={(params) => fetchPolicyRules(params as never)}
                renderFilters={(filters, set) => (
                  <>
                    <InputNumber
                      placeholder="school_id"
                      style={{ width: 120 }}
                      value={(filters.school_id as number) ?? undefined}
                      onChange={(v) => set("school_id", v ?? undefined)}
                    />
                    <Select
                      allowClear
                      placeholder="规则类型"
                      style={{ width: 150 }}
                      value={(filters.policy_type as string) || undefined}
                      onChange={(v) => set("policy_type", v || undefined)}
                      options={Object.entries(POLICY_TYPE_NAMES).map(([value, label]) => ({
                        value,
                        label,
                      }))}
                    />
                  </>
                )}
              />
            ),
          },
          {
            key: "documents",
            label: "文档浏览",
            children: (
              <DataBrowser
                key={`docs-${refreshKey}`}
                title="政策文档"
                description="gk_news 存量章程/简章/政策/计划，file_hash 去重，origin_page_id 溯源"
                columns={POLICY_DOC_COLUMNS}
                fetchFn={(params) => fetchPolicyDocuments(params as never)}
                renderFilters={(filters, set) => (
                  <>
                    <InputNumber
                      placeholder="school_id"
                      style={{ width: 120 }}
                      value={(filters.school_id as number) ?? undefined}
                      onChange={(v) => set("school_id", v ?? undefined)}
                    />
                    <Select
                      allowClear
                      placeholder="文档类型"
                      style={{ width: 150 }}
                      value={(filters.news_type as string) || undefined}
                      onChange={(v) => set("news_type", v || undefined)}
                      options={Object.entries(POLICY_NEWS_TYPE_NAMES).map(([value, label]) => ({
                        value,
                        label,
                      }))}
                    />
                    <Input
                      allowClear
                      placeholder="标题关键词"
                      style={{ width: 160 }}
                      value={(filters.keyword as string) ?? ""}
                      onChange={(e) => set("keyword", e.target.value || undefined)}
                    />
                  </>
                )}
              />
            ),
          },
        ]}
      />
    </>
  );
}


// ---- 主页面 ----

export default function GaokaoDataPage() {
  const [overview, setOverview] = useState<GaokaoOverview | null>(null);
  const [config, setConfig] = useState<GaokaoSyncConfig | null>(null);
  const [configUpdating, setConfigUpdating] = useState(false);
  const [jobs, setJobs] = useState<GaokaoSyncJob[]>([]);
  const [jobsTotal, setJobsTotal] = useState(0);
  const [jobsPage, setJobsPage] = useState(1);
  const [jobsLoading, setJobsLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);

  const loadOverview = useCallback(async () => {
    try {
      const data = await fetchGaokaoOverview();
      setOverview(data);
      setConfig(data.config);
    } catch {
      // 拦截器统一提示
    }
  }, []);

  const loadJobs = useCallback(async (page: number) => {
    setJobsLoading(true);
    try {
      const resp = await fetchGaokaoSyncJobs(page, 20);
      setJobs(resp.items);
      setJobsTotal(resp.total);
      setJobsPage(page);
    } catch {
      // 拦截器统一提示
    } finally {
      setJobsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOverview();
    loadJobs(1);
    const timer = setInterval(() => {
      loadOverview();
      loadJobs(1);
    }, REFRESH_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [loadOverview, loadJobs]);

  const handleSync = async () => {
    setSyncing(true);
    try {
      await triggerGaokaoSync();
      message.success("同步任务已启动，后台执行中");
      await loadOverview();
      await loadJobs(1);
    } catch {
      // 拦截器统一提示（含 409 已同步中）
    } finally {
      setSyncing(false);
    }
  };

  const handleConfigChange = async (enabled: boolean) => {
    if (!config) return;
    setConfigUpdating(true);
    try {
      const updated = await updateGaokaoSyncConfig(enabled, config.interval_hours);
      setConfig(updated);
      message.success(enabled ? "定期同步已启用" : "定期同步已关闭");
    } catch {
      // 拦截器统一提示
    } finally {
      setConfigUpdating(false);
    }
  };

  const handleIntervalChange = async (hours: number) => {
    if (!config) return;
    setConfigUpdating(true);
    try {
      const updated = await updateGaokaoSyncConfig(config.enabled, hours);
      setConfig(updated);
      message.success(`同步间隔已设为 ${hours} 小时`);
    } catch {
      // 拦截器统一提示
    } finally {
      setConfigUpdating(false);
    }
  };

  const lastJob = overview?.last_job ?? null;
  const running = overview?.running ?? false;

  const jobColumns: ColumnsType<GaokaoSyncJob> = [
    { title: "作业 ID", dataIndex: "id", width: 90 },
    {
      title: "状态",
      dataIndex: "status",
      width: 90,
      render: (v: string) => (
        <Tag color={JOB_STATUS_COLORS[v] ?? "default"}>{JOB_STATUS_LABELS[v] ?? v}</Tag>
      ),
    },
    {
      title: "触发方式",
      dataIndex: "trigger",
      width: 100,
      render: (v: string) => (v === "schedule" ? <Tag color="purple">定期</Tag> : <Tag>手动</Tag>),
    },
    {
      title: "开始时间",
      dataIndex: "started_at",
      width: 170,
      render: (v: string) => dayjs(v).format("YYYY-MM-DD HH:mm:ss"),
    },
    {
      title: "完成时间",
      dataIndex: "finished_at",
      width: 170,
      render: (v: string | null) => (v ? dayjs(v).format("YYYY-MM-DD HH:mm:ss") : "-"),
    },
    {
      title: "各域结果",
      dataIndex: "stats",
      render: (stats: Record<string, { rows?: number; seconds?: number }>) => {
        const entries = Object.entries(stats ?? {});
        if (entries.length === 0) return "-";
        return (
          <Space size={4} wrap>
            {entries.map(([domain, s]) => (
              <Tag key={domain} style={{ marginInlineEnd: 4 }}>
                {DOMAIN_META[domain]?.statsLabel ?? domain}: {s.rows ?? 0} 行
              </Tag>
            ))}
          </Space>
        );
      },
    },
    { title: "失败原因", dataIndex: "error_message", ellipsis: true },
  ];

  const tabs = DOMAIN_ORDER.map((domain) => {
    const meta = DOMAIN_META[domain];
    const common = { title: meta.title, description: meta.description };
    return {
      key: domain,
      label: meta.tab,
      children:
        domain === "college" ? (
          <CollegeBrowser {...common} />
        ) : domain === "special" ? (
          <SpecialBrowser {...common} />
        ) : domain === "college_special" ? (
          <CollegeSpecialBrowser {...common} />
        ) : domain === "score_special" ? (
          <ScoreSpecialBrowser {...common} />
        ) : domain === "score_province" ? (
          <ScoreProvinceBrowser {...common} />
        ) : (
          <SectionBrowser {...common} />
        ),
    };
  });
  tabs.push({ key: "policy", label: "招生政策", children: <PolicyBrowser /> });

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Row gutter={16}>
        <Col xs={24} lg={8}>
          <Card
            title={
              <Space>
                <SyncOutlined spin={running} />
                数据同步
              </Space>
            }
            extra={
              <Badge
                status={
                  running ? "processing" : lastJob?.status === "failed" ? "error" : "success"
                }
                text={running ? "同步进行中" : "空闲"}
              />
            }
          >
            <Space direction="vertical" size={12} style={{ width: "100%" }}>
              <Button
                type="primary"
                icon={<SyncOutlined />}
                loading={syncing}
                disabled={running}
                onClick={handleSync}
                block
              >
                {running ? "同步进行中…" : "立即同步"}
              </Button>
              <div>
                <Space>
                  <Switch
                    checked={config?.enabled ?? false}
                    loading={configUpdating}
                    onChange={handleConfigChange}
                  />
                  <span>定期同步</span>
                  <Select<number>
                    value={config?.interval_hours ?? 24}
                    disabled={!config?.enabled || configUpdating}
                    style={{ width: 120 }}
                    onChange={handleIntervalChange}
                    options={[
                      { value: 6, label: "每 6 小时" },
                      { value: 12, label: "每 12 小时" },
                      { value: 24, label: "每 24 小时" },
                      { value: 48, label: "每 48 小时" },
                    ]}
                  />
                </Space>
              </div>
              <div>
                <Text type="secondary">上次同步：</Text>
                <Text>
                  {config?.last_run_at
                    ? `${dayjs(config.last_run_at).format("MM-DD HH:mm")}（${
                        JOB_STATUS_LABELS[config.last_run_status ?? ""] ?? config.last_run_status
                      }）`
                    : "尚未同步"}
                </Text>
              </div>
              <div>
                <Text type="secondary">业务数据总量：</Text>
                <Text strong>{overview?.total_rows ?? 0}</Text>
                <Text type="secondary"> 条</Text>
              </div>
            </Space>
          </Card>
        </Col>
        <Col xs={24} lg={16}>
          <Row gutter={[16, 16]}>
            {DOMAIN_ORDER.map((domain) => (
              <Col key={domain} xs={12} md={8}>
                <Card size="small">
                  <Statistic
                    title={DOMAIN_META[domain].statsLabel}
                    value={overview?.counts[domain] ?? 0}
                  />
                </Card>
              </Col>
            ))}
          </Row>
        </Col>
      </Row>

      <Card title="同步历史" size="small">
        <Table<GaokaoSyncJob>
          rowKey="id"
          size="small"
          loading={jobsLoading}
          columns={jobColumns}
          dataSource={jobs}
          scroll={{ x: "max-content" }}
          pagination={{
            current: jobsPage,
            pageSize: 20,
            total: jobsTotal,
            showTotal: (t) => `共 ${t} 次`,
            onChange: (p) => loadJobs(p),
          }}
        />
      </Card>

      <Tabs items={tabs} />
    </Space>
  );
}
