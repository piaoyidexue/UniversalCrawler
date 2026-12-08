// 志愿方案公开分享页：无鉴权只读展示（诊断摘要 + 志愿表 + 体检结论）。
// 位于 MainLayout 之外，分享链接直达。
import { SafetyCertificateOutlined, SolutionOutlined } from "@ant-design/icons";
import {
  Alert,
  Card,
  Col,
  Progress,
  Result,
  Row,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import { fetchSharedPlan } from "../api/advisor";
import type { AdvisorHealthCheck, AdvisorProbTag, AdvisorSharedPlan, AdvisorVolunteerItem } from "../api/types";

const { Text, Title } = Typography;

const TAG_COLORS: Record<AdvisorProbTag, string> = {
  冲: "volcano",
  稳: "gold",
  保: "green",
};

const HEALTH_LEVEL_ALERT: Record<string, "error" | "warning" | "info"> = {
  error: "error",
  warning: "warning",
  info: "info",
};

export default function SharePlanPage() {
  const { token } = useParams<{ token: string }>();
  const [shared, setShared] = useState<AdvisorSharedPlan | null>(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);

  useEffect(() => {
    if (!token) {
      setNotFound(true);
      setLoading(false);
      return;
    }
    setLoading(true);
    fetchSharedPlan(token)
      .then(setShared)
      .catch(() => setNotFound(true))
      .finally(() => setLoading(false));
  }, [token]);

  if (loading) {
    return (
      <div style={{ display: "flex", justifyContent: "center", paddingTop: 120 }}>
        <Spin size="large" />
      </div>
    );
  }
  if (notFound || !shared) {
    return <Result status="404" title="分享链接不存在或已失效" subTitle="请联系方案创建者重新生成分享链接" />;
  }

  const health = shared.health;
  const columns: ColumnsType<AdvisorVolunteerItem> = [
    {
      title: "序号",
      dataIndex: "sort_order",
      width: 70,
      render: (value: number) => <Text type="secondary">{value}</Text>,
    },
    {
      title: "院校",
      dataIndex: "school_name",
      render: (value: string | null, record) => (
        <Space size={4} wrap>
          <Text strong>{value}</Text>
          {record.special_group && <Tag>{record.special_group}</Tag>}
        </Space>
      ),
    },
    {
      title: "梯度",
      dataIndex: "tag",
      width: 110,
      render: (tag: AdvisorProbTag | null, record) =>
        tag ? (
          <Tag color={TAG_COLORS[tag]}>
            {tag} {record.probability ?? "?"}%
          </Tag>
        ) : (
          "-"
        ),
    },
    {
      title: "投档位次",
      dataIndex: "min_section",
      width: 110,
      render: (value: number | null) => (value ? value.toLocaleString() : "-"),
    },
  ];
  if ((health?.mode ?? "").includes("专业组")) {
    columns.push({
      title: "服从调剂",
      dataIndex: "adjust",
      width: 100,
      render: (value: boolean) => (value ? "是" : "否"),
    });
  }

  return (
    <div
      style={{
        minHeight: "100vh",
        background: "linear-gradient(135deg, #f5f7fa 0%, #e6ecf5 100%)",
        padding: "32px 16px",
      }}
    >
      <div style={{ maxWidth: 880, margin: "0 auto" }}>
        <Space direction="vertical" size={16} style={{ width: "100%" }}>
          <Space align="center">
            <SolutionOutlined style={{ fontSize: 24, color: "#1677ff" }} />
            <Title level={4} style={{ margin: 0 }}>
              {shared.name}
            </Title>
            <Tag color="blue">志愿方案分享</Tag>
          </Space>

          <Card>
            <Row gutter={16}>
              <Col span={6}>
                <Statistic title="省份 / 科类" value={`${shared.province_name ?? "-"} · ${shared.type_name ?? "-"}`} />
              </Col>
              <Col span={6}>
                <Statistic title="高考分数" value={shared.score ?? "-"} suffix="分" />
              </Col>
              <Col span={6}>
                <Statistic title="省排名" value={shared.rank ?? "-"} suffix="位" />
              </Col>
              <Col span={6}>
                <Statistic title="志愿数" value={shared.items.length} suffix={`项`} />
              </Col>
            </Row>
          </Card>

          {health && (
            <Card
              size="small"
              title={
                <Space>
                  <SafetyCertificateOutlined />
                  志愿表体检 · {health.mode ?? "模式未配置"} · 上限 {health.volunteer_max}
                </Space>
              }
            >
              <Space direction="vertical" size={8} style={{ width: "100%" }}>
                <Space align="center">
                  <Progress
                    type="dashboard"
                    percent={health.score ?? 0}
                    size={110}
                    status={
                      (health.score ?? 0) >= 80
                        ? "success"
                        : (health.score ?? 0) >= 50
                          ? "normal"
                          : "exception"
                    }
                  />
                  <Text type="secondary">健康度评分：满分 100，扣分项见下方检查结论。</Text>
                </Space>
                {health.checks.length === 0 ? (
                  <Alert type="success" showIcon message="全部检查通过" />
                ) : (
                  health.checks.map((check: AdvisorHealthCheck) => (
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
          )}

          <Card title="志愿表（按投档顺序）">
            <Table<AdvisorVolunteerItem>
              rowKey="id"
              size="small"
              columns={columns}
              dataSource={shared.items}
              pagination={false}
            />
          </Card>

          <Text type="secondary" style={{ textAlign: "center", display: "block" }}>
            本分享页为只读展示 · 由志愿填报助手生成
          </Text>
        </Space>
      </div>
    </div>
  );
}
