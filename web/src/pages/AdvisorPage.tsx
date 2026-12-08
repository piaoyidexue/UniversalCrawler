// 志愿填报助手：入场诊断 -> 工作台（推荐池 + 志愿表 + 体检 + 导出/分享）。
// 三步式单页：定位置（诊断）→ 筛范围/避暗坑（推荐池+依据+纯度）→ 排顺序/去填报（志愿表+导出）。
import { Line } from "@ant-design/charts";
import {
  AimOutlined,
  ArrowDownOutlined,
  ArrowUpOutlined,
  CheckCircleOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  PlusOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  ShareAltOutlined,
  SolutionOutlined,
} from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Collapse,
  Divider,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  List,
  Modal,
  Popconfirm,
  Progress,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Switch,
  Tag,
  Typography,
  message,
} from "antd";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  addPlanItems,
  createPlan,
  createPlanShare,
  deletePlan,
  deletePlanItem,
  diagnoseScore,
  downloadPlanXlsx,
  fetchAdvisorProfile,
  fetchAdvisorProvinceModes,
  fetchAdvisorTypeOptions,
  fetchCollegeEvidence,
  fetchGroupPurity,
  fetchPlan,
  fetchPlanHealth,
  fetchPlanSimulate,
  fetchPlans,
  fetchPolicyRules,
  fetchRecommendations,
  fetchSchoolMajors,
  sortPlan,
  updateAdvisorProfile,
  updatePlanItem,
} from "../api/advisor";
import type {
  AdvisorDiagnoseResult,
  AdvisorEvidenceResult,
  AdvisorHealthResult,
  AdvisorMajorsResult,
  AdvisorPlan,
  AdvisorPlanListItem,
  AdvisorProbTag,
  AdvisorProfile,
  AdvisorProvinceMode,
  AdvisorPurityResult,
  AdvisorRecommendItem,
  AdvisorRecommendResult,
  AdvisorTypeOption,
  AdvisorVolunteerItem,
  MajorOption,
  PlanSimulateResult,
  PolicyRule,
} from "../api/types";

const { Text, Title } = Typography;

// 六类政策规则中文名（与后端 constants.POLICY_TYPE_NAMES 对齐）
const POLICY_TYPE_NAMES: Record<string, string> = {
  subject_requirement: "选科要求",
  batch_rule: "批次志愿",
  major_restriction: "专业限制",
  admission_rule: "录取规则",
  bonus_policy: "加分政策",
  special_program: "专项计划",
};

// 冲稳保三色（与后端 tag 分级对齐）
const TAG_COLORS: Record<AdvisorProbTag, string> = {
  冲: "volcano",
  稳: "gold",
  保: "green",
};
const TAG_BORDER: Record<AdvisorProbTag, string> = {
  冲: "#ff7875",
  稳: "#ffc53d",
  保: "#95de64",
};

// 推荐池标签筛选（键与后端 RECOMMEND_TAGS/CITY_TAGS 对齐）
const RECOMMEND_TAG_OPTIONS: { value: string; label: string }[] = [
  { value: "public", label: "公办" },
  { value: "985", label: "985" },
  { value: "211", label: "211" },
  { value: "dual_class", label: "双一流" },
  { value: "subject_a", label: "学科评估A" },
  { value: "first_tier", label: "一线城市" },
  { value: "jzh", label: "江浙沪" },
  { value: "cy", label: "川渝" },
  { value: "jjj", label: "京津冀" },
];

const SUBJECT_OPTIONS = ["物理", "化学", "生物", "政治", "历史", "地理"].map((s) => ({
  value: s,
  label: s,
}));

const VISION_OPTIONS = ["正常", "色弱", "色盲"].map((s) => ({ value: s, label: s }));
const LANGUAGE_OPTIONS = ["英语", "日语", "俄语", "德语", "法语", "西班牙语"].map((s) => ({
  value: s,
  label: s,
}));

const HEALTH_LEVEL_ALERT: Record<string, "error" | "warning" | "info"> = {
  error: "error",
  warning: "warning",
  info: "info",
};

// 冷门专业关键词（与后端 constants.COLD_SPECIAL_KEYWORDS 对齐，用于招生专业标注）
const COLD_SPECIAL_KEYWORDS: string[] = [
  "护理",
  "助产",
  "农学",
  "园艺",
  "植物保护",
  "植物生产",
  "动物医学",
  "动物科学",
  "水产",
  "草业",
  "林学",
  "森林",
  "蚕学",
  "茶学",
  "烟草",
  "种子科学",
  "智慧农业",
  "采矿",
  "矿物",
  "地质",
  "石油工程",
  "油气储运",
  "海洋工程",
  "冶金",
  "金属材料",
  "纺织",
  "轻化",
  "包装工程",
  "印刷",
  "核工程",
  "辐射防护",
  "中外合作",
  "高收费",
  "民族班",
  "预科",
  "定向",
  "边防",
  "乡村振兴",
  "殡葬",
  "家政",
  "老年",
  "档案",
  "图书情报",
  "社会工作",
  "思想政治教育",
  "市场营销",
  "旅游管理",
  "酒店管理",
  "电子商务",
  "物流管理",
  "人力资源",
  "物业管理",
  "文化产业管理",
];

// 专业名（双源统一取用）
function majorNameOf(m: MajorOption): string {
  return m.spname ?? m.special_name ?? "";
}

// 王牌专业口径（与后端 purity._is_elite 对齐）：国家级特色/国家一流/学科评估 A
function isEliteMajor(m: MajorOption): boolean {
  if (m.nation_feature === "1" || m.nation_first_class === "1") {
    return true;
  }
  return (m.xueke_rank_score ?? "").startsWith("A");
}

function coldHits(name: string): string[] {
  return COLD_SPECIAL_KEYWORDS.filter((kw) => name.includes(kw));
}

// ---- 入场诊断 ----

interface DiagnoseFormValues {
  optionKey: string;
  score: number;
}

function DiagnoseStep({ onDone }: { onDone: (d: AdvisorDiagnoseResult) => void }) {
  const [modes, setModes] = useState<AdvisorProvinceMode[]>([]);
  const [options, setOptions] = useState<AdvisorTypeOption[]>([]);
  const [provinceId, setProvinceId] = useState<number | undefined>();
  const [diagnosis, setDiagnosis] = useState<AdvisorDiagnoseResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [form] = Form.useForm<DiagnoseFormValues>();

  useEffect(() => {
    fetchAdvisorProvinceModes().then(setModes).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!provinceId) {
      setOptions([]);
      form.setFieldValue("optionKey", undefined);
      return;
    }
    fetchAdvisorTypeOptions(provinceId)
      .then((resp) => setOptions(resp.options))
      .catch(() => setOptions([]));
  }, [provinceId, form]);

  const handleDiagnose = async (values: DiagnoseFormValues) => {
    const option = options[Number(values.optionKey)];
    if (!option) {
      message.warning("请先选择科类与批次");
      return;
    }
    setLoading(true);
    try {
      const result = await diagnoseScore({
        province_id: provinceId as number,
        type_id: option.type_id,
        level_id: option.level_id,
        score: values.score,
        batch_name: option.batch_name,
      });
      setDiagnosis(result);
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ maxWidth: 960, margin: "0 auto" }}>
      <Card style={{ marginBottom: 16 }}>
        <Space direction="vertical" size={4} style={{ width: "100%" }}>
          <Title level={4} style={{ margin: 0 }}>
            <SolutionOutlined /> 志愿填报助手
          </Title>
          <Text type="secondary">
            第一步：定位置。输入省份、科类与分数，按一分一段表换算省排名与等位分。
          </Text>
        </Space>
        <Divider />
        <Form<DiagnoseFormValues> form={form} layout="inline" onFinish={handleDiagnose}>
          <Form.Item label="省份" required style={{ marginBottom: 12 }}>
            <Select
              style={{ width: 140 }}
              placeholder="选择省份"
              value={provinceId}
              onChange={setProvinceId}
              options={modes.map((m) => ({ value: m.province_id, label: m.province_name }))}
              showSearch
              optionFilterProp="label"
            />
          </Form.Item>
          <Form.Item
            name="optionKey"
            label="科类/批次"
            rules={[{ required: true, message: "请选择科类与批次" }]}
            style={{ marginBottom: 12 }}
          >
            <Select
              style={{ minWidth: 220 }}
              placeholder="选择科类与批次"
              disabled={!provinceId}
              options={options.map((o, idx) => ({
                value: idx,
                // level_id 区分本科/专科等层次（后端按 type+level+batch+year 去重）
                label: `${o.type_name} · ${o.batch_name ?? "未命名批次"} · ${o.year} · L${o.level_id}`,
              }))}
              showSearch
              optionFilterProp="label"
            />
          </Form.Item>
          <Form.Item
            name="score"
            label="分数"
            rules={[{ required: true, message: "请输入分数" }]}
            style={{ marginBottom: 12 }}
          >
            <InputNumber min={0} max={750} style={{ width: 110 }} placeholder="如 600" />
          </Form.Item>
          <Form.Item style={{ marginBottom: 12 }}>
            <Button type="primary" htmlType="submit" loading={loading}>
              开始诊断
            </Button>
          </Form.Item>
        </Form>
      </Card>
      {diagnosis && <DiagnosisCard diagnosis={diagnosis} onStart={() => onDone(diagnosis)} />}
    </div>
  );
}

// ---- 诊断结果卡 ----

function DiagnosisCard({
  diagnosis,
  onStart,
}: {
  diagnosis: AdvisorDiagnoseResult;
  onStart: () => void;
}) {
  const eq = diagnosis.equivalent;
  return (
    <Card>
      <Space direction="vertical" size={16} style={{ width: "100%" }}>
        <Row gutter={16}>
          <Col span={8}>
            <Statistic
              title={`省排名（${diagnosis.year ?? "-"}年 ${diagnosis.batch_name ?? ""}）`}
              value={diagnosis.rank ?? "-"}
              valueStyle={{ fontSize: 44, color: "#1677ff" }}
              suffix="位"
            />
          </Col>
          <Col span={8}>
            <Statistic
              title="超越考生"
              value={diagnosis.beat_percent ?? "-"}
              precision={1}
              suffix="%"
            />
          </Col>
          <Col span={8}>
            <Statistic
              title={`等位分（${eq?.year ?? "-"}年等效分）`}
              value={eq ? String(eq.score) : "-"}
              suffix="分"
            />
          </Col>
        </Row>
        {diagnosis.notes.map((note) => (
          <Alert key={note} type="warning" showIcon message={note} />
        ))}
        <Divider style={{ margin: "4px 0" }}>同分位次标杆院校</Divider>
        {diagnosis.benchmarks.length === 0 ? (
          <Empty description="暂无标杆院校数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : (
          <List
            size="small"
            dataSource={diagnosis.benchmarks}
            renderItem={(bench) => (
              <List.Item>
                <Space wrap>
                  <Tag color={bench.tag === "985" ? "red" : bench.tag === "211" ? "blue" : "default"}>
                    {bench.tag}
                  </Tag>
                  <Text strong>{bench.name}</Text>
                  {bench.dual_class_name && <Tag color="purple">双一流</Tag>}
                  <Text type="secondary">
                    {[bench.city_name, bench.nature_name].filter(Boolean).join(" · ")}
                  </Text>
                  <Tag color="geekblue">投档位次 {bench.min_section ?? "-"}</Tag>
                </Space>
              </List.Item>
            )}
          />
        )}
        <Button type="primary" size="large" block onClick={onStart}>
          开始规划志愿
        </Button>
      </Space>
    </Card>
  );
}

// ---- 依据抽屉：近 3 年位次折线 + 专业组纯度 ----

interface EvidenceDrawerProps {
  item: AdvisorRecommendItem | null;
  provinceId: number;
  typeId: number;
  myRank: number;
  open: boolean;
  onClose: () => void;
}

function EvidenceDrawer({ item, provinceId, typeId, myRank, open, onClose }: EvidenceDrawerProps) {
  const [evidence, setEvidence] = useState<AdvisorEvidenceResult | null>(null);
  const [purity, setPurity] = useState<AdvisorPurityResult | null>(null);
  const [majors, setMajors] = useState<AdvisorMajorsResult | null>(null);
  const [policyRules, setPolicyRules] = useState<PolicyRule[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open || !item) {
      return;
    }
    setLoading(true);
    setEvidence(null);
    setPurity(null);
    setMajors(null);
    setPolicyRules([]);
    Promise.all([
      fetchCollegeEvidence(item.school_id, provinceId, typeId).catch(() => null),
      fetchGroupPurity(item.school_id, provinceId).catch(() => null),
      fetchSchoolMajors(item.school_id, provinceId, typeId).catch(() => null),
      fetchPolicyRules({ school_id: item.school_id, page_size: 50 })
        .then((resp) => resp.items)
        .catch(() => []),
    ])
      .then(([ev, pu, ma, rules]) => {
        setEvidence(ev);
        setPurity(pu);
        setMajors(ma);
        setPolicyRules(rules);
      })
      .finally(() => setLoading(false));
  }, [open, item, provinceId, typeId]);

  const years = useMemo(() => evidence?.years ?? item?.evidence ?? [], [evidence, item]);
  const chartData = useMemo(() => {
    if (years.length === 0) {
      return [];
    }
    const minYear = Math.min(...years.map((y) => y.year));
    const maxYear = Math.max(...years.map((y) => y.year));
    return [
      ...years.map((y) => ({
        year: `${y.year}年`,
        value: y.min_section,
        series: "该校投档位次",
      })),
      { year: `${minYear}年`, value: myRank, series: "我的位次" },
      { year: `${maxYear}年`, value: myRank, series: "我的位次" },
    ];
  }, [years, myRank]);

  return (
    <Drawer
      title={item ? `${item.name} · 报考依据` : "报考依据"}
      width={560}
      open={open}
      onClose={onClose}
    >
      {!item ? null : (
        <Spin spinning={loading}>
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            {evidence?.flag && (
              <Alert type="warning" showIcon message={`大小年提示：${evidence.flag}`} />
            )}
            <Card size="small" title="近 3 年投档位次">
              {chartData.length === 0 ? (
                <Empty description="暂无历史位次数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
              ) : (
                <Line
                  data={chartData}
                  xField="year"
                  yField="value"
                  colorField="series"
                  height={240}
                  point={{ shapeField: "circle", sizeField: 4 }}
                  style={{ lineWidth: 2 }}
                />
              )}
            </Card>
            <Card size="small" title="专业组纯度（防雷）">
              {purity?.notes && purity.notes.length > 0 ? (
                <Alert type="info" showIcon message={purity.notes.join("；")} />
              ) : null}
              {purity?.groups.length === 0 && !purity?.notes?.length ? (
                <Empty description="暂无专业组数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
              ) : null}
              {purity?.groups.map((group) => (
                <Card key={group.special_group} size="small" style={{ marginBottom: 8 }}>
                  <Space direction="vertical" size={4} style={{ width: "100%" }}>
                    <Space wrap>
                      <Text strong>{group.special_group}</Text>
                      <Tag color="geekblue">{group.special_count} 个专业</Tag>
                      <Tag color="green">王牌 {group.elite_count}</Tag>
                      <Tag color="orange">冷门 {group.cold_count}</Tag>
                      <Text type="secondary">纯度 {group.purity}</Text>
                    </Space>
                    {group.cold_names.length > 0 && (
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        冷门专业：{group.cold_names.join("、")}
                      </Text>
                    )}
                    {group.risk && (
                      <Alert type="error" showIcon message={group.message ?? "冷门专业占比过高"} />
                    )}
                  </Space>
                </Card>
              ))}
            </Card>
            <Card size="small" title="招生专业（分数线优先 + 目录兜底）">
              {majors?.note ? <Alert type="info" showIcon message={majors.note} /> : null}
              {majors && majors.items.length === 0 ? (
                <Empty description="暂无招生专业数据" image={Empty.PRESENTED_IMAGE_SIMPLE} />
              ) : null}
              <List
                size="small"
                dataSource={majors?.items ?? []}
                renderItem={(m) => {
                  const name = majorNameOf(m);
                  const cold = coldHits(name);
                  const catalogBadges = [
                    m.nation_feature === "1" ? "国家级特色" : null,
                    m.nation_first_class === "1" ? "国家一流本科" : null,
                    m.xueke_rank_score ? `学科评估 ${m.xueke_rank_score}` : null,
                  ].filter(Boolean);
                  return (
                    <List.Item>
                      <Space direction="vertical" size={2} style={{ width: "100%" }}>
                        <Space size={6} wrap>
                          <Text strong style={{ fontSize: 12 }}>
                            {name}
                          </Text>
                          <Tag color={m.source === "score" ? "geekblue" : "default"}>
                            {m.source === "score" ? "分数线" : "目录"}
                          </Tag>
                          {m.source === "score" && m.min_section != null && (
                            <Text type="secondary" style={{ fontSize: 12 }}>
                              位次 {m.min_section}
                            </Text>
                          )}
                          {m.source === "score" && m.sg_info ? <Tag>{m.sg_info}</Tag> : null}
                          {isEliteMajor(m) ? <Tag color="green">王牌</Tag> : null}
                          {cold.length > 0 ? <Tag color="orange">冷门</Tag> : null}
                        </Space>
                        {m.source === "catalog" &&
                          (m.limit_year || m.level2_name || m.level3_name) && (
                            <Text type="secondary" style={{ fontSize: 12 }}>
                              {[m.limit_year ? `学制 ${m.limit_year}` : null, m.level2_name, m.level3_name]
                                .filter(Boolean)
                                .join(" · ")}
                            </Text>
                          )}
                        {m.source === "catalog" && catalogBadges.length > 0 && (
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            {catalogBadges.join("、")}
                          </Text>
                        )}
                      </Space>
                    </List.Item>
                  );
                }}
              />
            </Card>
            <Card size="small" title="招生政策依据（章程规则）">
              {policyRules.length === 0 ? (
                <Empty
                  description="暂无该章程结构化规则（可到招生政策 Tab 触发存量解析）"
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                />
              ) : (
                <List
                  size="small"
                  dataSource={policyRules}
                  renderItem={(rule) => {
                    const quote = (rule.rule_content?.quote as string) || null;
                    return (
                      <List.Item>
                        <Space direction="vertical" size={2} style={{ width: "100%" }}>
                          <Space size={6} wrap>
                            <Tag color="geekblue">
                              {POLICY_TYPE_NAMES[rule.policy_type] ?? rule.policy_type}
                            </Tag>
                            <Text strong style={{ fontSize: 12 }}>
                              {rule.rule_key}
                            </Text>
                            {rule.effective_year && (
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                {rule.effective_year} 年
                              </Text>
                            )}
                          </Space>
                          {quote && (
                            <Text type="secondary" style={{ fontSize: 12 }}>
                              原文引用：{quote}
                            </Text>
                          )}
                        </Space>
                      </List.Item>
                    );
                  }}
                />
              )}
            </Card>
          </Space>
        </Spin>
      )}
    </Drawer>
  );
}

// ---- 推荐池（左栏）----

interface RecommendPoolProps {
  diagnosis: AdvisorDiagnoseResult;
  planId: number;
  profile: AdvisorProfile | null;
  refreshKey: number;
  onAdded: () => void;
}

function RecommendPool({ diagnosis, planId, profile, refreshKey, onAdded }: RecommendPoolProps) {
  const [result, setResult] = useState<AdvisorRecommendResult | null>(null);
  const [tags, setTags] = useState<string[]>([]);
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [loading, setLoading] = useState(false);
  const [evidenceItem, setEvidenceItem] = useState<AdvisorRecommendItem | null>(null);
  const [addingId, setAddingId] = useState<number | null>(null);

  useEffect(() => {
    if (!diagnosis.rank) {
      return;
    }
    setLoading(true);
    fetchRecommendations({
      province_id: diagnosis.province_id,
      type_id: diagnosis.type_id,
      rank: diagnosis.rank,
      tags,
      keyword: keyword || undefined,
      page,
      page_size: pageSize,
    })
      .then(setResult)
      .catch(() => undefined)
      .finally(() => setLoading(false));
  }, [diagnosis, tags, keyword, page, pageSize, refreshKey]);

  const handleAdd = async (item: AdvisorRecommendItem) => {
    setAddingId(item.school_id);
    try {
      await addPlanItems(planId, [
        {
          school_id: item.school_id,
          probability: item.probability ?? undefined,
          tag: item.tag ?? undefined,
          min_section: item.min_section ?? undefined,
        },
      ]);
      message.success(`已加入志愿表：${item.name}`);
      onAdded();
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setAddingId(null);
    }
  };

  const subjects = profile
    ? [profile.subject1, profile.subject2, profile.subject3].filter(Boolean)
    : [];

  return (
    <Card
      title="推荐池（冲稳保）"
      size="small"
      extra={<Text type="secondary">{result ? `共 ${result.total} 所` : ""}</Text>}
    >
      <Space direction="vertical" size={12} style={{ width: "100%" }}>
        <Space wrap>
          <Select
            mode="multiple"
            allowClear
            placeholder="标签筛选"
            style={{ minWidth: 260 }}
            value={tags}
            onChange={(values) => {
              setTags(values);
              setPage(1);
            }}
            options={RECOMMEND_TAG_OPTIONS}
          />
          <Input.Search
            placeholder="搜索院校名称"
            allowClear
            style={{ width: 180 }}
            onSearch={(value) => {
              setKeyword(value.trim());
              setPage(1);
            }}
          />
        </Space>
        {subjects.length === 3 ? (
          <Alert
            type="info"
            showIcon
            message={`已按你的选科 ${subjects.join(" / ")} 屏蔽不匹配院校（档案抽屉可修改）`}
          />
        ) : (
          <Alert
            type="warning"
            showIcon
            message="尚未配置三门选科，推荐未做选科屏蔽（右上角防雷档案可配置）"
          />
        )}
        {result?.type_limited && (
          <Alert
            type="warning"
            showIcon
            message="该省投档线数据无文理区分字段，推荐未按科类过滤"
          />
        )}
        {result && result.excluded_total > 0 && (
          <Collapse
            size="small"
            items={[
              {
                key: "excluded",
                label: `已筛除 ${result.excluded_total} 所不匹配院校（点击展开原因）`,
                children: (
                  <List
                    size="small"
                    dataSource={result.excluded}
                    renderItem={(ex) => (
                      <List.Item>
                        <Space direction="vertical" size={0} style={{ width: "100%" }}>
                          <Text strong style={{ fontSize: 12 }}>
                            {ex.name}
                          </Text>
                          <Text type="warning" style={{ fontSize: 12 }}>
                            因 {ex.reasons.join("；") || "政策规则限制"} 被排除
                          </Text>
                          {ex.rule_refs?.length > 0 && (
                            <Text type="secondary" style={{ fontSize: 12 }}>
                              章程引用：{(ex.rule_refs[0].quote as string) || ""}
                            </Text>
                          )}
                        </Space>
                      </List.Item>
                    )}
                  />
                ),
              },
            ]}
          />
        )}
        <Spin spinning={loading}>
          <List
            size="small"
            dataSource={result?.items ?? []}
            locale={{ emptyText: <Empty description="暂无推荐" image={Empty.PRESENTED_IMAGE_SIMPLE} /> }}
            pagination={
              result && result.total > pageSize
                ? {
                    current: page,
                    pageSize,
                    total: result.total,
                    size: "small",
                    onChange: setPage,
                    showSizeChanger: true,
                    onShowSizeChange: (_current, size) => {
                      setPageSize(size);
                      setPage(1);
                    },
                  }
                : false
            }
            renderItem={(item) => (
              <List.Item
                style={{
                  borderLeft: item.tag ? `3px solid ${TAG_BORDER[item.tag]}` : undefined,
                  paddingLeft: 8,
                }}
                actions={[
                  <Button
                    key="add"
                    size="small"
                    type="primary"
                    ghost
                    icon={<PlusOutlined />}
                    loading={addingId === item.school_id}
                    onClick={() => handleAdd(item)}
                  >
                    加入
                  </Button>,
                  <Button
                    key="evidence"
                    size="small"
                    icon={<EditOutlined />}
                    onClick={() => setEvidenceItem(item)}
                  >
                    依据
                  </Button>,
                ]}
              >
                <List.Item.Meta
                  title={
                    <Space size={4} wrap>
                      <Text strong>{item.name}</Text>
                      {item.f985 && <Tag color="red">985</Tag>}
                      {item.f211 && !item.f985 && <Tag color="blue">211</Tag>}
                      {item.dual_class_name && <Tag color="purple">双一流</Tag>}
                      {item.subject_a && <Tag color="cyan">学科A</Tag>}
                      {item.nature_name === "公办" && <Tag color="green">公办</Tag>}
                    </Space>
                  }
                  description={
                    <Space direction="vertical" size={0}>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {[item.city_name, item.province_name].filter(Boolean).join(" · ")}
                        {item.min_section ? ` · 投档位次 ${item.min_section}` : ""}
                      </Text>
                      {item.subject_note && (
                        <Text type="warning" style={{ fontSize: 12 }}>
                          {item.subject_note}
                        </Text>
                      )}
                    </Space>
                  }
                />
                <Space direction="vertical" align="end" size={2}>
                  {item.tag && (
                    <Tag color={TAG_COLORS[item.tag]} style={{ marginRight: 0 }}>
                      {item.tag} {item.probability ?? "?"}%
                    </Tag>
                  )}
                  {item.flags.length > 0 && (
                    <Text type="warning" style={{ fontSize: 12 }}>
                      {item.flags.join("、")}
                    </Text>
                  )}
                </Space>
              </List.Item>
            )}
          />
        </Spin>
      </Space>
      <EvidenceDrawer
        item={evidenceItem}
        provinceId={diagnosis.province_id}
        typeId={diagnosis.type_id}
        myRank={diagnosis.rank ?? 0}
        open={evidenceItem !== null}
        onClose={() => setEvidenceItem(null)}
      />
    </Card>
  );
}

// ---- 选专业弹窗 ----

interface MajorPickerModalProps {
  open: boolean;
  schoolName: string | null;
  schoolId: number;
  provinceId: number;
  typeId: number;
  selected: string[];
  saving: boolean;
  onCancel: () => void;
  onSave: (names: string[]) => void;
}

function MajorPickerModal({
  open,
  schoolName,
  schoolId,
  provinceId,
  typeId,
  selected,
  saving,
  onCancel,
  onSave,
}: MajorPickerModalProps) {
  const [result, setResult] = useState<AdvisorMajorsResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [keyword, setKeyword] = useState("");
  const [picked, setPicked] = useState<string[]>([]);

  useEffect(() => {
    if (!open) {
      return;
    }
    setLoading(true);
    setKeyword("");
    setPicked(selected);
    setResult(null);
    fetchSchoolMajors(schoolId, provinceId, typeId)
      .then(setResult)
      .catch(() => undefined)
      .finally(() => setLoading(false));
  }, [open, schoolId, provinceId, typeId, selected]);

  const options = useMemo(() => {
    const kw = keyword.trim();
    const items = result?.items ?? [];
    return kw ? items.filter((m) => majorNameOf(m).includes(kw)) : items;
  }, [result, keyword]);

  const toggle = (name: string, checked: boolean) => {
    setPicked((prev) => (checked ? [...prev, name] : prev.filter((n) => n !== name)));
  };

  return (
    <Modal
      title={schoolName ? `选择意向专业：${schoolName}` : "选择意向专业"}
      open={open}
      width={640}
      confirmLoading={saving}
      okText="保存"
      cancelText="取消"
      onOk={() => onSave(picked)}
      onCancel={onCancel}
    >
      <Space direction="vertical" size={12} style={{ width: "100%" }}>
        <Space align="center">
          <Input
            allowClear
            placeholder="搜索专业名（如 计算机）"
            prefix={<SearchOutlined />}
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            style={{ width: 260 }}
          />
          <Text type="secondary" style={{ fontSize: 12 }}>
            {result ? `共 ${options.length} 个专业` : ""}
            {result?.source === "catalog" ? "（目录数据，无位次/选科要求）" : ""}
          </Text>
        </Space>
        <Spin spinning={loading}>
          {options.length === 0 && !loading ? (
            <Empty description="无匹配专业" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <List
              size="small"
              style={{ maxHeight: 420, overflowY: "auto" }}
              dataSource={options}
              renderItem={(m) => {
                const name = majorNameOf(m);
                const cold = coldHits(name);
                return (
                  <List.Item>
                    <Space direction="vertical" size={2} style={{ width: "100%" }}>
                      <Space size={6} wrap>
                        <Checkbox
                          checked={picked.includes(name)}
                          onChange={(e) => toggle(name, e.target.checked)}
                        />
                        <Text strong style={{ fontSize: 12 }}>
                          {name}
                        </Text>
                        {m.special_group ? <Tag>{m.special_group}</Tag> : null}
                        {m.source === "score" && m.min_section != null && (
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            位次 {m.min_section}
                          </Text>
                        )}
                        {m.source === "score" && m.sg_info ? <Tag>{m.sg_info}</Tag> : null}
                        {isEliteMajor(m) ? <Tag color="green">王牌</Tag> : null}
                        {cold.length > 0 ? <Tag color="orange">冷门</Tag> : null}
                        <Tag color={m.source === "score" ? "geekblue" : "default"}>
                          {m.source === "score" ? "分数线" : "目录"}
                        </Tag>
                      </Space>
                    </Space>
                  </List.Item>
                );
              }}
            />
          )}
        </Spin>
        <Text type="secondary" style={{ fontSize: 12 }}>
          已选 {picked.length} 个专业，保存后志愿表体检将按所选专业校验选科与限制规则。
        </Text>
      </Space>
    </Modal>
  );
}

// ---- 志愿表（右栏）----

interface PlanBoardProps {
  plan: AdvisorPlan;
  health: AdvisorHealthResult | null;
  provinceId: number;
  typeId: number;
  onChanged: () => void;
}

function PlanBoard({ plan, health, provinceId, typeId, onChanged }: PlanBoardProps) {
  const [busyId, setBusyId] = useState<number | null>(null);
  const [sorting, setSorting] = useState(false);
  const [simulate, setSimulate] = useState<PlanSimulateResult | null>(null);
  const [simulating, setSimulating] = useState(false);
  const [pickerItem, setPickerItem] = useState<AdvisorVolunteerItem | null>(null);
  const items = plan.items ?? [];
  const mode = health?.mode ?? "";
  const volunteerMax = health?.volunteer_max ?? 0;
  const vacancy = volunteerMax > 0 ? Math.max(0, volunteerMax - items.length) : null;
  const showAdjust = mode.includes("专业组") && health?.has_adjust !== false;

  // 切换方案时清空上一方案的模拟结果
  useEffect(() => {
    setSimulate(null);
  }, [plan.id]);

  const handleSimulate = async () => {
    setSimulating(true);
    try {
      setSimulate(await fetchPlanSimulate(plan.id));
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setSimulating(false);
    }
  };

  const run = async (action: () => Promise<unknown>) => {
    try {
      await action();
      onChanged();
    } catch {
      // 错误提示由拦截器统一弹出
    }
  };

  const handleMove = (itemId: number, move: "up" | "down") => {
    setBusyId(itemId);
    run(() => updatePlanItem(plan.id, itemId, { move })).finally(() => setBusyId(null));
  };

  const handleToggleAdjust = (itemId: number, adjust: boolean) => {
    setBusyId(itemId);
    run(() => updatePlanItem(plan.id, itemId, { adjust })).finally(() => setBusyId(null));
  };

  const handleDelete = (itemId: number) => {
    setBusyId(itemId);
    run(() => deletePlanItem(plan.id, itemId)).finally(() => setBusyId(null));
  };

  const handleSort = () => {
    setSorting(true);
    run(() => sortPlan(plan.id)).finally(() => setSorting(false));
  };

  const handleSaveMajors = async (itemId: number, names: string[]) => {
    setBusyId(itemId);
    try {
      await updatePlanItem(plan.id, itemId, { major_names: names });
      setPickerItem(null);
      onChanged();
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setBusyId(null);
    }
  };

  return (
    <Card
      size="small"
      title="志愿表"
      extra={
        <Space>
          {vacancy !== null && (
            <Text type="secondary">
              已填 {items.length} / {volunteerMax}（空位 {vacancy}）
            </Text>
          )}
          <Button size="small" icon={<ArrowUpOutlined />} loading={sorting} onClick={handleSort}>
            一键理顺
          </Button>
          <Button size="small" icon={<AimOutlined />} loading={simulating} onClick={handleSimulate}>
            模拟出档
          </Button>
        </Space>
      }
    >
      <Space direction="vertical" size={12} style={{ width: "100%" }}>
        {health && <HealthPanel health={health} />}
        {simulate &&
          (simulate.unmatched ? (
            <Alert
              type="warning"
              showIcon
              message={`参考模拟：你的位次 ${simulate.rank} 未达任一志愿去年投档位次，可能滑档（${
                simulate.data_year ? `${simulate.data_year} 年数据` : "无投档线数据"
              }）`}
              description={simulate.note ?? undefined}
            />
          ) : (
            <Alert
              type="success"
              showIcon
              icon={<CheckCircleOutlined />}
              message={`参考模拟：预计第 ${(simulate.matched_index ?? 0) + 1} 志愿出档 —— ${simulate.school}（你的位次 ${simulate.rank} ≤ 去年投档位次 ${simulate.matched_min_section ?? "-"}）`}
              description={simulate.note ?? undefined}
            />
          ))}
        {items.length === 0 ? (
          <Empty description="从左侧推荐池加入院校" />
        ) : (
          <List
            size="small"
            dataSource={items}
            renderItem={(item, idx) => (
              <List.Item
                style={{
                  borderLeft: item.tag ? `3px solid ${TAG_BORDER[item.tag]}` : undefined,
                  paddingLeft: 8,
                  backgroundColor:
                    simulate && !simulate.unmatched && simulate.matched_index === idx
                      ? "#f6ffed"
                      : undefined,
                }}
                actions={[
                  <Button
                    key="up"
                    size="small"
                    type="text"
                    icon={<ArrowUpOutlined />}
                    disabled={idx === 0}
                    loading={busyId === item.id}
                    onClick={() => handleMove(item.id, "up")}
                  />,
                  <Button
                    key="down"
                    size="small"
                    type="text"
                    icon={<ArrowDownOutlined />}
                    disabled={idx === items.length - 1}
                    loading={busyId === item.id}
                    onClick={() => handleMove(item.id, "down")}
                  />,
                  <Popconfirm
                    key="del"
                    title="移除该志愿？"
                    onConfirm={() => handleDelete(item.id)}
                  >
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                  </Popconfirm>,
                ]}
              >
                <Space direction="vertical" size={0} style={{ width: "100%" }}>
                  <Space size={6} wrap>
                    <Text type="secondary">{item.sort_order}.</Text>
                    <Text strong>{item.school_name}</Text>
                    {item.special_group && <Tag>{item.special_group}</Tag>}
                    {item.major_names && item.major_names.length > 0 && (
                      <Space size={4} wrap>
                        {item.major_names.map((name) => (
                          <Tag
                            key={name}
                            color="blue"
                            style={{ cursor: "pointer" }}
                            onClick={() => setPickerItem(item)}
                          >
                            {name}
                          </Tag>
                        ))}
                      </Space>
                    )}
                    <Button
                      size="small"
                      type="link"
                      style={{ padding: 0 }}
                      onClick={() => setPickerItem(item)}
                    >
                      选专业
                    </Button>
                    {item.tag && (
                      <Tag color={TAG_COLORS[item.tag]}>
                        {item.tag} {item.probability ?? "?"}%
                      </Tag>
                    )}
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      位次 {item.min_section ?? "-"}
                    </Text>
                  </Space>
                  {showAdjust && (
                    <Space size={6}>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        服从调剂
                      </Text>
                      <Switch
                        size="small"
                        checked={item.adjust}
                        loading={busyId === item.id}
                        onChange={(checked) => handleToggleAdjust(item.id, checked)}
                      />
                    </Space>
                  )}
                </Space>
              </List.Item>
            )}
          />
        )}
      </Space>
      <MajorPickerModal
        open={pickerItem !== null}
        schoolName={pickerItem?.school_name ?? null}
        schoolId={pickerItem?.school_id ?? 0}
        provinceId={provinceId}
        typeId={typeId}
        selected={pickerItem?.major_names ?? []}
        saving={pickerItem ? busyId === pickerItem.id : false}
        onCancel={() => setPickerItem(null)}
        onSave={(names) => {
          if (pickerItem) {
            void handleSaveMajors(pickerItem.id, names);
          }
        }}
      />
    </Card>
  );
}

// ---- 健康度面板 ----

function HealthPanel({ health }: { health: AdvisorHealthResult }) {
  if (health.score === null && health.notes?.length) {
    return <Alert type="info" showIcon message={health.notes.join("；")} />;
  }
  const score = health.score ?? 0;
  const status = score >= 80 ? "success" : score >= 50 ? "normal" : "exception";
  return (
    <Card size="small" title={`志愿表体检 · ${health.mode ?? ""} · 上限 ${health.volunteer_max ?? "-"}`}>
      <Space direction="vertical" size={8} style={{ width: "100%" }}>
        <Space align="center">
          <Progress
            type="dashboard"
            percent={score}
            size={110}
            status={status}
            format={(p) => <Text strong style={{ fontSize: 20 }}>{p}</Text>}
          />
          <Text type="secondary">
            体检覆盖梯度倒挂、保底数量、冲刺占比、空位与调剂风险五类检查。
          </Text>
        </Space>
        {health.checks.length === 0 ? (
          <Alert type="success" showIcon icon={<CheckCircleOutlined />} message="全部检查通过" />
        ) : (
          health.checks.map((check) => (
            <Alert
              key={`${check.code}-${check.message}`}
              type={HEALTH_LEVEL_ALERT[check.level] ?? "info"}
              showIcon
              message={check.message}
            />
          ))
        )}
      </Space>
    </Card>
  );
}

// ---- 防雷档案抽屉 ----

interface ProfileDrawerProps {
  open: boolean;
  profile: AdvisorProfile | null;
  onClose: () => void;
  onSaved: () => void;
}

function ProfileDrawer({ open, profile, onClose, onSaved }: ProfileDrawerProps) {
  const [form] = Form.useForm<Record<string, unknown>>();
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      form.setFieldsValue({
        color_vision: profile?.color_vision ?? undefined,
        height: profile?.height ?? undefined,
        foreign_language: profile?.foreign_language ?? undefined,
        english_score: profile?.english_score ?? undefined,
        math_score: profile?.math_score ?? undefined,
        tuition_limit: profile?.tuition_limit ?? undefined,
        subject1: profile?.subject1 ?? undefined,
        subject2: profile?.subject2 ?? undefined,
        subject3: profile?.subject3 ?? undefined,
      });
    }
  }, [open, profile, form]);

  const handleSave = async () => {
    const values = await form.validateFields();
    setSaving(true);
    try {
      await updateAdvisorProfile({
        color_vision: (values.color_vision as string) || undefined,
        height: (values.height as string) || undefined,
        foreign_language: (values.foreign_language as string) || undefined,
        english_score: (values.english_score as number) ?? undefined,
        math_score: (values.math_score as number) ?? undefined,
        tuition_limit: (values.tuition_limit as number) ?? undefined,
        subject1: (values.subject1 as string) || undefined,
        subject2: (values.subject2 as string) || undefined,
        subject3: (values.subject3 as string) || undefined,
      });
      message.success("防雷档案已保存，推荐将按新选科重新屏蔽");
      onSaved();
      onClose();
    } catch {
      // 校验失败或接口错误（拦截器已提示）
    } finally {
      setSaving(false);
    }
  };

  return (
    <Drawer
      title="防雷档案（选科 / 身体条件 / 预算）"
      width={420}
      open={open}
      onClose={onClose}
      extra={
        <Button type="primary" loading={saving} onClick={handleSave}>
          保存
        </Button>
      }
    >
      <Form form={form} layout="vertical">
        <Form.Item name="subject1" label="选科一" rules={[{ required: true, message: "请选择选科一" }]}>
          <Select options={SUBJECT_OPTIONS} placeholder="如 物理" />
        </Form.Item>
        <Form.Item name="subject2" label="选科二" rules={[{ required: true, message: "请选择选科二" }]}>
          <Select options={SUBJECT_OPTIONS} placeholder="如 化学" />
        </Form.Item>
        <Form.Item name="subject3" label="选科三" rules={[{ required: true, message: "请选择选科三" }]}>
          <Select options={SUBJECT_OPTIONS} placeholder="如 生物" />
        </Form.Item>
        <Divider style={{ margin: "8px 0" }}>身体条件</Divider>
        <Form.Item name="color_vision" label="色觉">
          <Select options={VISION_OPTIONS} allowClear placeholder="正常 / 色弱 / 色盲" />
        </Form.Item>
        <Form.Item name="height" label="身高">
          <Input placeholder="如 170cm（部分专业有身高要求）" />
        </Form.Item>
        <Form.Item name="foreign_language" label="外语语种">
          <Select options={LANGUAGE_OPTIONS} allowClear placeholder="如 英语" />
        </Form.Item>
        <Divider style={{ margin: "8px 0" }}>成绩与预算</Divider>
        <Form.Item name="english_score" label="英语单科成绩">
          <InputNumber min={0} max={150} style={{ width: "100%" }} placeholder="0-150" />
        </Form.Item>
        <Form.Item name="math_score" label="数学单科成绩">
          <InputNumber min={0} max={150} style={{ width: "100%" }} placeholder="0-150" />
        </Form.Item>
        <Form.Item name="tuition_limit" label="学费上限（元/年）">
          <InputNumber min={0} style={{ width: "100%" }} placeholder="如 20000（部分专业高收费）" />
        </Form.Item>
      </Form>
    </Drawer>
  );
}

// ---- 工作台 ----

interface WorkspaceProps {
  diagnosis: AdvisorDiagnoseResult;
}

function Workspace({ diagnosis }: WorkspaceProps) {
  const [plans, setPlans] = useState<AdvisorPlanListItem[]>([]);
  const [activePlanId, setActivePlanId] = useState<number | null>(null);
  const [plan, setPlan] = useState<AdvisorPlan | null>(null);
  const [health, setHealth] = useState<AdvisorHealthResult | null>(null);
  const [profile, setProfile] = useState<AdvisorProfile | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const [shareUrl, setShareUrl] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [newPlanName, setNewPlanName] = useState("");
  const [initializing, setInitializing] = useState(true);
  const [refreshKey, setRefreshKey] = useState(0);

  const defaultPlanName = `${diagnosis.province_name ?? ""}${diagnosis.type_name}${diagnosis.score}分`;

  const loadPlan = useCallback(async (planId: number) => {
    const [planData, healthData] = await Promise.all([fetchPlan(planId), fetchPlanHealth(planId)]);
    setPlan(planData);
    setHealth(healthData);
  }, []);

  // 初始化：加载方案列表（无方案则自动创建）与防雷档案
  useEffect(() => {
    let cancelled = false;
    (async () => {
      setInitializing(true);
      try {
        let list = await fetchPlans();
        if (list.length === 0) {
          const created = await createPlan({
            name: defaultPlanName,
            province_id: diagnosis.province_id,
            province_name: diagnosis.province_name ?? undefined,
            type_id: diagnosis.type_id,
            score: diagnosis.score,
            rank: diagnosis.rank ?? undefined,
          });
          list = await fetchPlans();
          if (cancelled) {
            return;
          }
          setPlans(list);
          setActivePlanId(created.id);
          await loadPlan(created.id);
        } else {
          if (cancelled) {
            return;
          }
          setPlans(list);
          setActivePlanId(list[0].id);
          await loadPlan(list[0].id);
        }
        const profileData = await fetchAdvisorProfile();
        if (!cancelled) {
          setProfile(profileData);
        }
      } catch {
        // 错误提示由拦截器统一弹出
      } finally {
        if (!cancelled) {
          setInitializing(false);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSwitchPlan = async (planId: number) => {
    setActivePlanId(planId);
    await loadPlan(planId);
  };

  const handleCreatePlan = async () => {
    const name = newPlanName.trim() || `${defaultPlanName}${plans.length + 1}`;
    const created = await createPlan({
      name,
      province_id: diagnosis.province_id,
      province_name: diagnosis.province_name ?? undefined,
      type_id: diagnosis.type_id,
      score: diagnosis.score,
      rank: diagnosis.rank ?? undefined,
    });
    setCreateOpen(false);
    setNewPlanName("");
    setPlans(await fetchPlans());
    setActivePlanId(created.id);
    await loadPlan(created.id);
    message.success(`已创建方案：${created.name}`);
  };

  const handleDeletePlan = async () => {
    if (activePlanId === null) {
      return;
    }
    await deletePlan(activePlanId);
    const list = await fetchPlans();
    setPlans(list);
    if (list.length === 0) {
      setActivePlanId(null);
      setPlan(null);
      setHealth(null);
    } else {
      setActivePlanId(list[0].id);
      await loadPlan(list[0].id);
    }
    message.success("方案已删除");
  };

  const handleShare = async () => {
    if (activePlanId === null) {
      return;
    }
    const { url } = await createPlanShare(activePlanId);
    setShareUrl(`${window.location.origin}${url}`);
  };

  const handleExport = async () => {
    if (activePlanId === null) {
      return;
    }
    await downloadPlanXlsx(activePlanId);
    message.success("已导出 xlsx（专业代码列请按官方计划书手动补充）");
  };

  const handleProfileSaved = () => {
    setRefreshKey((key) => key + 1);
    fetchAdvisorProfile().then(setProfile).catch(() => undefined);
  };

  return (
    <Spin spinning={initializing}>
      <Space direction="vertical" size={12} style={{ width: "100%" }}>
        <Card size="small">
          <Space wrap split={<Divider type="vertical" />}>
            <Text strong>
              {diagnosis.province_name} · {diagnosis.type_name} · {diagnosis.batch_name ?? "-"}
            </Text>
            <Text>
              分数 <Text strong>{diagnosis.score}</Text>
            </Text>
            <Text>
              位次 <Text strong>{diagnosis.rank ?? "-"}</Text>
            </Text>
            <Space>
              <Text type="secondary">方案</Text>
              <Select
                style={{ minWidth: 220 }}
                value={activePlanId ?? undefined}
                placeholder="选择方案"
                onChange={handleSwitchPlan}
                options={plans.map((p) => ({
                  value: p.id,
                  label: `${p.name}（${p.item_count} 项）`,
                }))}
              />
              <Button size="small" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
                新建
              </Button>
              <Popconfirm title="删除当前方案？志愿项一并删除" onConfirm={handleDeletePlan}>
                <Button size="small" danger icon={<DeleteOutlined />} disabled={!activePlanId}>
                  删除
                </Button>
              </Popconfirm>
            </Space>
            <Button icon={<SafetyCertificateOutlined />} onClick={() => setProfileOpen(true)}>
              防雷档案
            </Button>
            <Button
              icon={<DownloadOutlined />}
              disabled={!activePlanId}
              onClick={handleExport}
            >
              导出
            </Button>
            <Button
              icon={<ShareAltOutlined />}
              disabled={!activePlanId}
              onClick={handleShare}
            >
              分享
            </Button>
          </Space>
        </Card>
        {activePlanId && plan ? (
          <Row gutter={12}>
            <Col xs={24} lg={11}>
              <RecommendPool
                diagnosis={diagnosis}
                planId={activePlanId}
                profile={profile}
                refreshKey={refreshKey}
                onAdded={() => loadPlan(activePlanId)}
              />
            </Col>
            <Col xs={24} lg={13}>
              <PlanBoard
                plan={plan}
                health={health}
                provinceId={diagnosis.province_id}
                typeId={diagnosis.type_id}
                onChanged={() => loadPlan(activePlanId)}
              />
            </Col>
          </Row>
        ) : (
          <Card>
            <Empty description="暂无方案">
              <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
                新建方案
              </Button>
            </Empty>
          </Card>
        )}
      </Space>
      <Modal
        title="新建志愿方案"
        open={createOpen}
        onOk={handleCreatePlan}
        onCancel={() => setCreateOpen(false)}
        okText="创建"
      >
        <Input
          placeholder={defaultPlanName}
          value={newPlanName}
          onChange={(e) => setNewPlanName(e.target.value)}
          maxLength={100}
        />
      </Modal>
      <Modal
        title="分享志愿方案"
        open={shareUrl !== null}
        onOk={() => setShareUrl(null)}
        onCancel={() => setShareUrl(null)}
        okText="关闭"
        cancelButtonProps={{ style: { display: "none" } }}
      >
        {shareUrl && (
          <Space direction="vertical" size={8} style={{ width: "100%" }}>
            <Text type="secondary">任何人在浏览器打开此链接即可查看（只读，不鉴权）：</Text>
            <Input.TextArea value={shareUrl} readOnly autoSize={{ minRows: 1 }} />
            <Button
              type="primary"
              icon={<ShareAltOutlined />}
              onClick={() => {
                navigator.clipboard.writeText(shareUrl).then(() => message.success("已复制分享链接"));
              }}
            >
              复制链接
            </Button>
          </Space>
        )}
      </Modal>
      <ProfileDrawer
        open={profileOpen}
        profile={profile}
        onClose={() => setProfileOpen(false)}
        onSaved={handleProfileSaved}
      />
    </Spin>
  );
}

// ---- 页面入口 ----

export default function AdvisorPage() {
  const [diagnosis, setDiagnosis] = useState<AdvisorDiagnoseResult | null>(null);
  return diagnosis ? (
    <Workspace diagnosis={diagnosis} />
  ) : (
    <DiagnoseStep onDone={setDiagnosis} />
  );
}
