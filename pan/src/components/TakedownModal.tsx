// 通知-下架提交弹窗：url/reason 必填，contact 可选；提交进入管理员审核队列。
import { Form, Input, message, Modal } from "antd";
import { useEffect, useState } from "react";

import { submitTakedown } from "../api";

interface TakedownFormValues {
  url: string;
  reason: string;
  contact?: string;
}

export default function TakedownModal({
  open,
  onClose,
  initialUrl,
}: {
  open: boolean;
  onClose: () => void;
  initialUrl?: string;
}) {
  const [form] = Form.useForm<TakedownFormValues>();
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (open) form.setFieldsValue({ url: initialUrl ?? "", reason: "", contact: "" });
  }, [open, initialUrl, form]);

  const handleOk = async () => {
    const values = await form.validateFields();
    setSubmitting(true);
    try {
      const data = await submitTakedown({
        url: values.url.trim(),
        reason: values.reason.trim(),
        contact: values.contact?.trim() || undefined,
      });
      message.success(`下架请求已提交（编号 #${data.id}），管理员审核通过后将封锁该链接`);
      form.resetFields();
      onClose();
    } catch {
      // 错误提示由拦截器统一弹出
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      title="通知-下架提交"
      open={open}
      onOk={handleOk}
      onCancel={onClose}
      confirmLoading={submitting}
      okText="提 交"
      destroyOnHidden
    >
      <Form<TakedownFormValues> form={form} layout="vertical" preserve={false}>
        <Form.Item
          name="url"
          label="侵权/违规分享链接"
          rules={[{ required: true, whitespace: true, message: "请填写需要下架的分享链接" }]}
        >
          <Input.TextArea rows={2} placeholder="https://pan.baidu.com/s/..." />
        </Form.Item>
        <Form.Item
          name="reason"
          label="下架理由"
          rules={[{ required: true, whitespace: true, message: "请填写下架理由" }]}
        >
          <Input.TextArea rows={3} placeholder="如：本人为版权方，该分享未经授权传播作品《...》" />
        </Form.Item>
        <Form.Item name="contact" label="联系方式（可选，便于核实与反馈）">
          <Input placeholder="邮箱 / 电话" maxLength={255} />
        </Form.Item>
      </Form>
    </Modal>
  );
}