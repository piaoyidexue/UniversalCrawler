// 关于/隐私声明页：数据来源、不托管文件、探活说明、通知-下架通道、隐私边界。
import { Card, Divider, Typography } from "antd";

const { Title, Paragraph } = Typography;

export default function AboutPage() {
  return (
    <Card>
      <Typography>
        <Title level={4}>关于本站</Title>
        <Paragraph>
          「盘搜」是一个网盘资源聚合搜索工具：通过长期采集公开网络渠道（Telegram
          公开频道、论坛、RSS、博客、开放资源库等）沉淀分享链接索引，并在搜索时并发聚合第三方
          网盘搜索源作为补充。本站与任何网盘官方均无关联。
        </Paragraph>

        <Divider />
        <Title level={5}>数据来源与内容边界</Title>
        <Paragraph>
          <ul>
            <li>所有链接均来自公开网络，本站仅索引链接与提取码，不托管、不存储、不传输任何文件内容；</li>
            <li>点击结果将跳转至网盘官方分享页，文件的实际内容与可用性以官方页面为准；</li>
            <li>每条资源标注来源数量与发现渠道类型，索引可溯源；</li>
            <li>「有效 / 未验证 / 已失效」为周期性探活结果，仅供参考，不构成可用性承诺。</li>
          </ul>
        </Paragraph>

        <Title level={5}>通知-下架（版权保护）</Title>
        <Paragraph>
          如果您是版权方或利害关系人，认为某条索引链接侵犯了您的合法权益，请通过页面右上角
          「下架提交」或结果卡片上的「下架」按钮提交通知（填写链接、理由与可选联系方式）。
          我们审核通过后会立即封锁该链接并加入封锁名单，后续采集将自动拦截，防止重复收录。
        </Paragraph>

        <Title level={5}>隐私声明</Title>
        <Paragraph>
          <ul>
            <li>本站无需注册登录，不收集姓名、邮箱等个人身份信息（下架通知中的联系方式仅用于核实与反馈，自愿填写）；</li>
            <li>为防滥用，服务端按 IP 做请求频率限制与每日搜索配额，计数仅存于服务进程内存，不落库、不做画像；</li>
            <li>搜索关键词会用于 5 分钟结果缓存以改善性能，缓存到期自动失效。</li>
          </ul>
        </Paragraph>

        <Title level={5}>使用限制</Title>
        <Paragraph>
          请遵守您所在地区的法律法规与网盘平台服务条款。本站提供的索引信息仅供个人学习研究
          参考，请在下载后 24 小时内删除，支持正版。
        </Paragraph>
      </Typography>
    </Card>
  );
}