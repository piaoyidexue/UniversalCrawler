// 快速查找页：按名称聚合查找（院校/专业 → 分数/排名/政策）+ 按分数/位次反查
// （冲稳保三档院校专业）。反查数据源为专业分数线（score_special 本科批）。
import { SearchOutlined } from "@ant-design/icons";
import {
  Button,
  Card,
  Col,
  Divider,
  Empty,
  Input,
  InputNumber,
  Row,
  Segmented,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useMemo, useState } from "react";

import {
  fetchAdvisorProvinceModes,
  fetchAdvisorTypeOptions,
} from "../api/advisor";
import { fetchQuickSearch, fetchReverseSearch } from "../api/gaokao";
import type {
  AdvisorProvinceMode,
  AdvisorTypeOption,
  QuickSearchAdmission,
  QuickSearchCatalogMajor,
  QuickSearchCollege,
  QuickSearchMajor,
  QuickSearchMajorSchool,
  QuickSearchResult,
  QuickSearchRule,
  QuickSearchScore,
  ReverseSearchItem,
  ReverseSearchResult,
  ReverseTag,
} from "../api/types";

const { Text, Title } = Typography;

// 政策六类规则中文名（与后端 constants 对齐）
const POLICY_TYPE_NAMES: Record<string, string> = {
  subject_requirement: "选科要求",
  batch_rule: "批次志愿",
  major_restriction: "专业限制",
  admission_rule: "录取规则",
  bonus_policy: "加分政策",
  special_program: "专项计划",
};

const TAG_COLORS: Record<ReverseTag, string> = { 冲: "volcano", 稳: "gold", 保: "green" };
const TAG_ORDER: ReverseTag[] = ["冲", "稳", "保"];

// ---- 模式一：按名称查找（迁移自 GaokaoDataPage 快速查找 Tab） ----

const QUICK_ADMISSION_COLUMNS: ColumnsType<QuickSearchAdmission> = [
  { title: "年份", dataIndex: "year", width: 70 },
  { title: "省份", dataIndex: "local_province_name", width: 90 },
  { title: "科类", dataIndex: "local_type_name", width: 90 },
  { title: "批次", dataIndex: "local_batch_name", width: 110 },
  { title: "最低分", dataIndex: "min", width: 80 },
  { title: "最低位次", dataIndex: "min_section", width: 90 },
];

const QUICK_SCORE_COLUMNS: ColumnsType<QuickSearchScore> = [
  { title: "专业名称", dataIndex: "spname", width: 260, fixed: "left" },
  { title: "省份", dataIndex: "local_province_name", width: 80 },
  { title: "科类", dataIndex: "local_type_name", width: 80 },
  { title: "年份", dataIndex: "year", width: 70 },
  { title: "最低分", dataIndex: "min", width: 80 },
  { title: "最低位次", dataIndex: "min_section", width: 90 },
  {
    title: "选科要求",
    dataIndex: "sg_info",
    width: 200,
    render: (v: string | null) => (v ? <Tooltip title={v}>{v}</Tooltip> : "-"),
  },
];

const QUICK_CATALOG_COLUMNS: ColumnsType<QuickSearchCatalogMajor> = [
  { title: "专业名称", dataIndex: "special_name", width: 220, fixed: "left" },
  { title: "专业类", dataIndex: "level3_name", width: 110 },
  { title: "门类", dataIndex: "level2_name", width: 90 },
  { title: "学制", dataIndex: "limit_year", width: 70 },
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
  {
    title: "学科评估",
    width: 90,
    render: (_: unknown, row) => row.xueke_rank_score ?? row.xueke_rank ?? "-",
  },
  { title: "软科等级", dataIndex: "ruanke_level", width: 90 },
];

const QUICK_MAJOR_COLUMNS: ColumnsType<QuickSearchMajor> = [
  { title: "专业名称", dataIndex: "name", width: 220, fixed: "left" },
  { title: "专业代码", dataIndex: "code", width: 100 },
  { title: "门类", dataIndex: "level2_name", width: 110 },
  { title: "专业类", dataIndex: "level3_name", width: 130 },
  {
    title: "开设院校",
    dataIndex: "schools",
    width: 110,
    render: (schools: QuickSearchMajorSchool[]) => `${schools.length} 所`,
  },
];

const QUICK_MAJOR_SCHOOL_COLUMNS: ColumnsType<QuickSearchMajorSchool> = [
  { title: "院校", dataIndex: "school_name", width: 220, fixed: "left" },
  { title: "省份", dataIndex: "province_name", width: 90 },
  {
    title: "标签",
    width: 170,
    render: (_: unknown, row) => (
      <Space size={4}>
        {row.f985 ? <Tag color="gold">985</Tag> : null}
        {row.f211 ? <Tag color="blue">211</Tag> : null}
        {row.dual_class_name ? <Tag color="purple">{row.dual_class_name}</Tag> : null}
      </Space>
    ),
  },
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
  {
    title: "学科评估",
    width: 90,
    render: (_: unknown, row) => row.xueke_rank_score ?? row.xueke_rank ?? "-",
  },
  { title: "学制", dataIndex: "limit_year", width: 70 },
  {
    title: "最新年 / 最低分 / 位次",
    width: 180,
    render: (_: unknown, row) =>
      row.latest_score ? (
        <Text>
          {row.latest_score.year} 年 {row.latest_score.min} 分 / {row.latest_score.min_section} 位
        </Text>
      ) : (
        <Text type="secondary">-</Text>
      ),
  },
  {
    title: "分数省份",
    width: 90,
    render: (_: unknown, row) => row.latest_score?.local_province_name ?? "-",
  },
];

function QuickSearch() {
  const [keyword, setKeyword] = useState("");
  const [result, setResult] = useState<QuickSearchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);

  const handleSearch = async (value: string) => {
    const kw = value.trim();
    if (!kw) return;
    setLoading(true);
    try {
      setResult(await fetchQuickSearch(kw));
      setSearched(true);
    } catch {
      // 拦截器统一提示
    } finally {
      setLoading(false);
    }
  };

  const renderRules = (rules: QuickSearchRule[]) =>
    rules.slice(0, 50).map((rule, idx) => (
      <div key={idx} style={{ marginBottom: 8 }}>
        <Space wrap size={4}>
          <Tag color="blue">{POLICY_TYPE_NAMES[rule.policy_type] ?? rule.policy_type}</Tag>
          {rule.major_name ? <Tag>{rule.major_name}</Tag> : null}
          {rule.effective_year != null ? (
            <Text type="secondary">{rule.effective_year} 年生效</Text>
          ) : null}
          {rule.policy_name ? <Text type="secondary">{rule.policy_name}</Text> : null}
        </Space>
        {rule.quote ? (
          <div>
            <Tooltip title={rule.quote}>
              <Text type="secondary" style={{ fontSize: 12, maxWidth: 720 }} ellipsis>
                “{rule.quote}”
              </Text>
            </Tooltip>
          </div>
        ) : Object.keys(rule.content).length ? (
          <div>
            <Text type="secondary" style={{ fontSize: 12, maxWidth: 720 }} ellipsis>
              {JSON.stringify(rule.content)}
            </Text>
          </div>
        ) : null}
      </div>
    ));

  const renderCollege = (college: QuickSearchCollege) => (
    <Card
      key={college.school_id}
      size="small"
      style={{ marginBottom: 12 }}
      title={
        <Space wrap>
          <Text strong>{college.name}</Text>
          {college.f985 ? <Tag color="gold">985</Tag> : null}
          {college.f211 ? <Tag color="blue">211</Tag> : null}
          {college.dual_class_name ? <Tag color="purple">{college.dual_class_name}</Tag> : null}
          {college.nature_name ? <Tag>{college.nature_name}</Tag> : null}
        </Space>
      }
      extra={
        <Text type="secondary">
          {[college.province_name, college.city_name, college.level_name, college.type_name]
            .filter(Boolean)
            .join(" · ")}
        </Text>
      }
    >
      <Tabs
        size="small"
        items={[
          {
            key: "admissions",
            label: `投档线（${college.admissions.length}）`,
            children: college.admissions.length ? (
              <Table<QuickSearchAdmission>
                rowKey={(r) => `${r.year}-${r.local_province_name}-${r.local_type_name}`}
                size="small"
                columns={QUICK_ADMISSION_COLUMNS}
                dataSource={college.admissions}
                pagination={false}
                scroll={{ x: "max-content" }}
              />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无投档线数据" />
            ),
          },
          {
            key: "scores",
            label: `专业分数线（${college.scores.length}）`,
            children: college.scores.length ? (
              <Table<QuickSearchScore>
                rowKey={(r, idx) => `${r.spname}-${r.year}-${idx}`}
                size="small"
                columns={QUICK_SCORE_COLUMNS}
                dataSource={college.scores}
                pagination={false}
                scroll={{ x: "max-content" }}
              />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无专业分数线数据" />
            ),
          },
          {
            key: "catalog",
            label: `学科排名（${college.catalog_majors.length}）`,
            children: college.catalog_majors.length ? (
              <Table<QuickSearchCatalogMajor>
                rowKey={(r) => `${r.special_name}-${r.level3_name}`}
                size="small"
                columns={QUICK_CATALOG_COLUMNS}
                dataSource={college.catalog_majors}
                pagination={false}
                scroll={{ x: "max-content" }}
              />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无专业目录/学科评估数据" />
            ),
          },
          {
            key: "rules",
            label: `相关政策（${college.rules.length}）`,
            children: college.rules.length ? (
              <div>
                {renderRules(college.rules)}
                {college.rules.length > 50 ? (
                  <Text type="secondary">… 规则较多，仅显示前 50 条</Text>
                ) : null}
              </div>
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无相关政策规则" />
            ),
          },
        ]}
      />
    </Card>
  );

  const renderMajors = () => (
    <Table<QuickSearchMajor>
      rowKey="special_id"
      size="small"
      columns={QUICK_MAJOR_COLUMNS}
      dataSource={result?.majors ?? []}
      pagination={false}
      scroll={{ x: "max-content" }}
      expandable={{
        expandedRowRender: (major) =>
          major.schools.length ? (
            <Table<QuickSearchMajorSchool>
              rowKey="school_id"
              size="small"
              columns={QUICK_MAJOR_SCHOOL_COLUMNS}
              dataSource={major.schools}
              pagination={false}
              scroll={{ x: "max-content" }}
            />
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无开设院校数据" />
          ),
      }}
    />
  );

  return (
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      <Text type="secondary">
        输入院校名或专业名，聚合展示该校/专业的投档线、专业分数线、学科排名与招生政策规则
      </Text>
      <Input.Search
        allowClear
        size="large"
        enterButton="快速查找"
        placeholder="如：河北工业大学 / 计算机科学与技术"
        loading={loading}
        value={keyword}
        onChange={(e) => setKeyword(e.target.value)}
        onSearch={handleSearch}
      />
      {searched && result && result.colleges.length === 0 && result.majors.length === 0 ? (
        <Empty description={`未找到与「${result.query}」相关的院校或专业`} />
      ) : null}
      {result?.colleges.length ? (
        <>
          <Divider orientation="left" plain>
            院校结果（{result.colleges.length}）
          </Divider>
          {result.colleges.map(renderCollege)}
        </>
      ) : null}
      {result?.majors.length ? (
        <>
          <Divider orientation="left" plain>
            专业结果（{result.majors.length}）
          </Divider>
          {renderMajors()}
        </>
      ) : null}
    </Space>
  );
}

// ---- 模式二：按分数/位次反查（冲稳保三档院校专业） ----

function ReverseSearch() {
  const [modes, setModes] = useState<AdvisorProvinceMode[]>([]);
  const [typeOptions, setTypeOptions] = useState<AdvisorTypeOption[]>([]);
  const [provinceId, setProvinceId] = useState<number | undefined>();
  const [typeId, setTypeId] = useState<number | undefined>();
  const [mode, setMode] = useState<"score" | "rank">("score");
  const [value, setValue] = useState<number | undefined>();
  const [result, setResult] = useState<ReverseSearchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);

  useEffect(() => {
    fetchAdvisorProvinceModes()
      .then((list) => {
        setModes(list);
        if (list.length) {
          setProvinceId((prev) => prev ?? list[0].province_id);
        }
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!provinceId) {
      setTypeOptions([]);
      return;
    }
    fetchAdvisorTypeOptions(provinceId)
      .then((resp) => {
        // 后端按 (type_id, level_id, batch_name, year) 返回组合，同科类会因
        // 年份/层次/批次拆成多条；反查仅需 type_id（年份由后端缺省取最新年），
        // 按 type_id 去重，label 保留该科类最新年份便于识别。
        const seen = new Set<number>();
        const unique = resp.options.filter((o) => {
          if (seen.has(o.type_id)) return false;
          seen.add(o.type_id);
          return true;
        });
        setTypeOptions(unique);
        // 优先默认选最新年物理类（type_name 含"物理"）选项
        setTypeId(
          (prev) => prev ?? unique.find((o) => o.type_name.includes("物理"))?.type_id,
        );
      })
      .catch(() => undefined);
  }, [provinceId]);

  const handleSearch = async () => {
    if (!provinceId || value == null) {
      return;
    }
    setLoading(true);
    try {
      const params = { mode, value, province_id: provinceId, type_id: typeId };
      setResult(await fetchReverseSearch(params));
      setSearched(true);
    } catch {
      // 拦截器统一提示
    } finally {
      setLoading(false);
    }
  };

  const columns: ColumnsType<ReverseSearchItem> = useMemo(() => {
    const base: ColumnsType<ReverseSearchItem> = [
      {
        title: "院校",
        dataIndex: "school_name",
        width: 240,
        fixed: "left",
        render: (v: string | null, row) => (
          <Space size={4} wrap>
            <Text strong>{v}</Text>
            {row.f985 ? <Tag color="gold">985</Tag> : null}
            {row.f211 ? <Tag color="blue">211</Tag> : null}
            {row.dual_class_name ? <Tag color="purple">{row.dual_class_name}</Tag> : null}
          </Space>
        ),
      },
      { title: "专业", dataIndex: "spname", width: 240 },
      { title: "年份", dataIndex: "year", width: 70 },
      {
        title: "最低分",
        dataIndex: "min",
        width: 90,
        render: (v: number | null) => (v == null ? "-" : <Text strong>{v}</Text>),
      },
      { title: "最低位次", dataIndex: "min_section", width: 100 },
    ];
    const tail: ColumnsType<ReverseSearchItem> = [
      {
        title: "选科要求",
        dataIndex: "sg_info",
        width: 200,
        render: (v: string | null) => (v ? <Tooltip title={v}>{v}</Tooltip> : "-"),
      },
      { title: "批次", dataIndex: "local_batch_name", width: 100 },
      { title: "招生类型", dataIndex: "zslx_name", width: 110 },
      {
        title: "院校所在地",
        width: 130,
        render: (_: unknown, row) => `${row.college_province ?? "-"} · ${row.city_name ?? "-"}`,
      },
    ];
    const mid =
      mode === "score"
        ? [
            {
              title: "线差（线-分）",
              dataIndex: "diff",
              width: 110,
              render: (v: number | null) =>
                v == null ? (
                  "-"
                ) : (
                  <Text type={v >= 0 ? "success" : "danger"} strong>
                    {v > 0 ? `+${v}` : v}
                  </Text>
                ),
            },
          ]
        : [
            {
              title: "位次比（线/考生）",
              dataIndex: "ratio",
              width: 120,
              render: (v: number | null) =>
                v == null ? "-" : <Text strong>{v.toFixed(2)}</Text>,
            },
          ];
    return [...base, ...mid, ...tail];
  }, [mode]);

  const renderBucket = (tag: ReverseTag) => {
    const items = (result?.items ?? []).filter((item) => item.tag === tag);
    if (!searched) return null;
    if (!items.length) {
      return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`暂无${tag}档结果`} />;
    }
    return (
      <Table<ReverseSearchItem>
        rowKey={(r) => `${r.school_id}-${r.spname}`}
        size="small"
        columns={columns}
        dataSource={items}
        pagination={{ pageSize: 20, showSizeChanger: false, showTotal: (t) => `共 ${t} 条` }}
        scroll={{ x: "max-content" }}
      />
    );
  };

  return (
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      <Text type="secondary">
        输入分数或位次，反查该省该年可报的院校专业（冲稳保三档，按专业分数线分档）
      </Text>
      <Card size="small">
        <Space wrap size={8}>
          <Select<number>
            showSearch
            optionFilterProp="label"
            placeholder="省份"
            style={{ width: 150 }}
            value={provinceId}
            onChange={(v) => {
              setProvinceId(v);
              setTypeId(undefined);
              setResult(null);
              setSearched(false);
            }}
            options={modes.map((m) => ({ value: m.province_id, label: m.province_name }))}
          />
          <Select<number>
            allowClear
            showSearch
            optionFilterProp="label"
            placeholder="科类（可选）"
            style={{ width: 150 }}
            value={typeId}
            onChange={setTypeId}
            options={typeOptions.map((o) => ({
              value: o.type_id,
              label: `${o.type_name} · ${o.year ?? ""}`,
            }))}
          />
          <Segmented
            options={[
              { label: "按分数", value: "score" },
              { label: "按位次", value: "rank" },
            ]}
            value={mode}
            onChange={(v) => setMode(v as "score" | "rank")}
          />
          <InputNumber
            placeholder={mode === "score" ? "如 600" : "如 15000"}
            style={{ width: 140 }}
            min={1}
            value={value}
            onChange={(v) => setValue(v ?? undefined)}
            onPressEnter={handleSearch}
          />
          <Button
            type="primary"
            icon={<SearchOutlined />}
            loading={loading}
            disabled={!provinceId || value == null}
            onClick={handleSearch}
          >
            反查
          </Button>
        </Space>
      </Card>
      {searched && result ? (
        result.total === 0 ? (
          <Empty
            description={
              result.notes.length
                ? result.notes.join("；")
                : "该条件下暂无匹配的院校专业（可尝试放宽科类或调整数值）"
            }
          />
        ) : (
          <>
            <Space wrap size={8}>
              <Text type="secondary">
                {result.province_name} · {result.year} 年 · 共 {result.total} 条
                {result.truncated ? "（仅显示前 500 条）" : ""}
              </Text>
              {result.type_limited ? (
                <Tag color="orange">科类区分数据不完整，未按文理过滤</Tag>
              ) : null}
              {result.notes.map((note) => (
                <Tag color="orange" key={note}>
                  {note}
                </Tag>
              ))}
            </Space>
            <Tabs
              size="small"
              items={TAG_ORDER.map((tag) => ({
                key: tag,
                label: (
                  <Space size={4}>
                    <Tag color={TAG_COLORS[tag]} style={{ marginInlineEnd: 0 }}>
                      {tag}
                    </Tag>
                    {result.counts[tag]}
                  </Space>
                ),
                children: renderBucket(tag),
              }))}
            />
          </>
        )
      ) : null}
    </Space>
  );
}

// ---- 页面 ----

export default function QuickSearchPage() {
  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Row gutter={16} align="middle">
        <Col flex="auto">
          <Title level={4} style={{ margin: 0 }}>
            快速查找
          </Title>
          <Text type="secondary">院校专业查询：名称聚合或分数/位次反查</Text>
        </Col>
      </Row>
      <Tabs
        items={[
          { key: "name", label: "按名称查找", children: <QuickSearch /> },
          { key: "reverse", label: "按分数/位次反查", children: <ReverseSearch /> },
        ]}
      />
    </Space>
  );
}
