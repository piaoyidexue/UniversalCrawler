// 新建抓取任务弹窗：批量粘贴种子 URL + 采集范围/深度/渲染模式等参数配置。
// SSRF 拦截等后端错误由 client 拦截器统一 Toast 提示。
import { Divider, Form, Input, InputNumber, Modal, Radio, Select, Switch } from "antd";
import { useState } from "react";

import client from "../api/client";
import type {
  JsonApiConfig,
  TaskCreateRequest,
  TaskCreateResponse,
} from "../api/types";

interface CreateTaskModalProps {
  open: boolean;
  onCancel: () => void;
  onCreated: (task: TaskCreateResponse) => void;
}

interface CreateTaskFormValues {
  task_name: string;
  seed_urls: string;
  scope: "domain" | "host";
  max_depth: number;
  max_pages: number;
  render_mode: "http" | "browser" | "auto";
  save_raw: boolean;
  ignore_query_params?: string[];
  // JSON API 通用采集（可选开关 + 配置项，点分键与后端 json_api_config 对齐）
  json_api_enabled?: boolean;
  "json_api_config.pagination"?: "page_param" | "none";
  "json_api_config.page_param"?: string;
  "json_api_config.page_size_param"?: string;
  "json_api_config.page_size"?: number;
  "json_api_config.list_path"?: string;
  "json_api_config.total_path"?: string;
  "json_api_config.detail_url_template"?: string;
  "json_api_config.ok_code"?: string;
}

// 逐行校验：每行须为 http/https URL
function parseSeedUrls(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

function validateSeedUrls(_rule: unknown, value: string) {
  const urls = parseSeedUrls(value ?? "");
  if (urls.length === 0) {
    return Promise.reject(new Error("请至少填写一个种子 URL"));
  }
  const invalid = urls.find((u) => !/^https?:\/\/.+/i.test(u));
  if (invalid) {
    return Promise.reject(new Error(`不是合法的 http(s) URL：${invalid}`));
  }
  return Promise.resolve();
}

export default function CreateTaskModal({
  open,
  onCancel,
  onCreated,
}: CreateTaskModalProps) {
  const [form] = Form.useForm<CreateTaskFormValues>();
  const [submitting, setSubmitting] = useState(false);
  const jsonApiEnabled = Form.useWatch("json_api_enabled", form);

  const handleOk = async () => {
    const values = await form.validateFields();
    let json_api_config: JsonApiConfig | null = null;
    if (values.json_api_enabled) {
      json_api_config = {
        pagination: values["json_api_config.pagination"] ?? "none",
        page_param: values["json_api_config.page_param"]?.trim() || "page",
        page_size_param: values["json_api_config.page_size_param"]?.trim() ?? "",
        page_size: values["json_api_config.page_size"] ?? 20,
        list_path: values["json_api_config.list_path"]?.trim() || "data",
        total_path: values["json_api_config.total_path"]?.trim() || null,
        detail_url_template:
          values["json_api_config.detail_url_template"]?.trim() || null,
        ok_code: values["json_api_config.ok_code"]?.trim() || "0000",
      };
    }
    const payload: TaskCreateRequest = {
      task_name: values.task_name.trim(),
      seed_urls: parseSeedUrls(values.seed_urls),
      scope: values.scope,
      max_depth: values.max_depth,
      max_pages: values.max_pages,
      render_mode: values.render_mode,
      save_raw: values.save_raw,
      ignore_query_params: values.ignore_query_params,
      json_api_config,
    };
    setSubmitting(true);
    try {
      const { data } = await client.post<TaskCreateResponse>("/api/v1/tasks", payload);
      form.resetFields();
      onCreated(data);
    } catch {
      // 错误提示由拦截器统一弹出（含 SSRF 拦截详情）
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = () => {
    form.resetFields();
    onCancel();
  };

  return (
    <Modal
      title="新建抓取任务"
      open={open}
      onOk={handleOk}
      onCancel={handleCancel}
      confirmLoading={submitting}
      okText="创建并运行"
      width={640}
      destroyOnHidden
    >
      <Form<CreateTaskFormValues>
        form={form}
        layout="vertical"
        initialValues={{
          scope: "domain",
          max_depth: 3,
          max_pages: 1000,
          render_mode: "auto",
          save_raw: true,
          json_api_enabled: false,
          "json_api_config.pagination": "none",
          "json_api_config.page_param": "page",
          "json_api_config.page_size_param": "size",
          "json_api_config.page_size": 20,
          "json_api_config.list_path": "data",
          "json_api_config.ok_code": "0000",
        }}
        preserve={false}
      >
        <Form.Item
          name="task_name"
          label="任务名称"
          rules={[{ required: true, whitespace: true, message: "请输入任务名称" }]}
        >
          <Input placeholder="例如：公司官网采集" maxLength={200} />
        </Form.Item>
        <Form.Item
          name="seed_urls"
          label="种子 URL（每行一个，支持批量粘贴）"
          rules={[{ validator: validateSeedUrls }]}
          extra="仅支持 http/https；内网地址会被 SSRF 防护拦截"
        >
          <Input.TextArea
            rows={5}
            placeholder={"https://example.com/\nhttps://example.com/docs/"}
          />
        </Form.Item>
        <Form.Item name="scope" label="采集范围">
          <Radio.Group
            options={[
              { value: "domain", label: "整个域名（含子域）" },
              { value: "host", label: "仅当前主机（不含子域）" },
            ]}
          />
        </Form.Item>
        <Form.Item
          name="max_depth"
          label="最大抓取深度（层）"
          rules={[{ required: true, message: "请设置抓取深度" }]}
        >
          <InputNumber min={0} max={20} style={{ width: 160 }} />
        </Form.Item>
        <Form.Item
          name="max_pages"
          label="最大页面数（页）"
          rules={[{ required: true, message: "请设置最大页面数" }]}
        >
          <InputNumber min={1} max={1_000_000} style={{ width: 200 }} />
        </Form.Item>
        <Form.Item name="render_mode" label="渲染模式">
          <Select
            options={[
              { value: "auto", label: "auto（自动判断）" },
              { value: "http", label: "http（纯 HTTP 请求）" },
              { value: "browser", label: "browser（Playwright 渲染）" },
            ]}
          />
        </Form.Item>
        <Form.Item name="save_raw" label="保存原始 HTML 快照" valuePropName="checked">
          <Switch />
        </Form.Item>
        <Form.Item
          name="ignore_query_params"
          label="忽略的查询参数（高级，回车添加）"
          tooltip="这些 query 参数会被移除后再做 URL 归一化去重"
        >
          <Select mode="tags" open={false} placeholder="例如：utm_source、ref" />
        </Form.Item>
        <Divider orientation="left" plain style={{ fontSize: 13 }}>
          JSON API 通用采集（可选）
        </Divider>
        <Form.Item
          name="json_api_enabled"
          label="JSON API 模式"
          valuePropName="checked"
          tooltip="开启后按下方配置驱动 JsonApiSpider / JsonApiParser，免写专用代码"
        >
          <Switch />
        </Form.Item>
        {jsonApiEnabled && (
          <>
            <Form.Item name="json_api_config.pagination" label="分页方式">
              <Radio.Group
                options={[
                  { value: "none", label: "无分页（单页响应）" },
                  { value: "page_param", label: "页码参数递增" },
                ]}
              />
            </Form.Item>
            <Form.Item
              name="json_api_config.list_path"
              label="列表路径（list_path）"
              tooltip="点分隔路径指向条目数组，如 data.item"
              rules={[{ required: true, whitespace: true, message: "请填写列表路径" }]}
            >
              <Input placeholder="data" maxLength={200} />
            </Form.Item>
            <Form.Item
              name="json_api_config.total_path"
              label="总数路径（total_path，可选）"
              tooltip="如 data.numFound；填写后按总数计算翻页终止，缺省以空列表页终止"
            >
              <Input placeholder="留空则按空列表页终止" maxLength={200} />
            </Form.Item>
            <Form.Item
              name="json_api_config.page_param"
              label="页码参数名（page_param）"
              rules={[{ required: true, whitespace: true, message: "请填写页码参数名" }]}
            >
              <Input placeholder="page" maxLength={20} />
            </Form.Item>
            <Form.Item
              name="json_api_config.page_size_param"
              label="每页条数参数名（page_size_param）"
              tooltip="留空表示不传每页条数参数"
            >
              <Input placeholder="size（留空则不传）" maxLength={20} />
            </Form.Item>
            <Form.Item
              name="json_api_config.page_size"
              label="每页条数（page_size）"
              rules={[{ required: true, message: "请设置每页条数" }]}
            >
              <InputNumber min={1} max={500} style={{ width: 160 }} />
            </Form.Item>
            <Form.Item
              name="json_api_config.detail_url_template"
              label="详情 URL 模板（可选）"
              tooltip="以条目字段占位符拼详情页 URL，如 https://host/x/{id}.json；模板域名必须属于种子域名"
            >
              <Input placeholder="留空则仅采集列表页" maxLength={2000} />
            </Form.Item>
            <Form.Item
              name="json_api_config.ok_code"
              label="业务成功码（ok_code）"
              tooltip="响应体中业务状态码字段值，与 code 字段比对判断请求是否成功"
              rules={[{ required: true, whitespace: true, message: "请填写业务成功码" }]}
            >
              <Input placeholder="0000" maxLength={50} />
            </Form.Item>
          </>
        )}
      </Form>
    </Modal>
  );
}
