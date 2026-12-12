// 公开站骨架：顶部导航（搜索/每日更新/关于）+ 下架提交入口 + 页脚合规声明。
import { CloudOutlined, DeleteOutlined } from "@ant-design/icons";
import { Button, Layout, Menu, Space, Typography } from "antd";
import { useState } from "react";
import { Link, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import TakedownModal from "./components/TakedownModal";
import AboutPage from "./pages/AboutPage";
import DailyPage from "./pages/DailyPage";
import SearchPage from "./pages/SearchPage";

const { Header, Content, Footer } = Layout;

const NAV_ITEMS = [
  { key: "/", label: "搜索" },
  { key: "/daily", label: "每日更新" },
  { key: "/about", label: "关于/声明" },
];

export default function App() {
  const navigate = useNavigate();
  const location = useLocation();
  const [takedownOpen, setTakedownOpen] = useState(false);

  return (
    <Layout style={{ minHeight: "100vh", background: "#f5f7fa" }}>
      <Header
        style={{
          display: "flex",
          alignItems: "center",
          gap: 24,
          background: "#fff",
          boxShadow: "0 1px 4px rgba(0,21,41,0.08)",
          position: "sticky",
          top: 0,
          zIndex: 10,
          paddingInline: 24,
        }}
      >
        <Link to="/" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <CloudOutlined style={{ fontSize: 22, color: "#1677ff" }} />
          <Typography.Text strong style={{ fontSize: 18, whiteSpace: "nowrap" }}>
            盘搜
          </Typography.Text>
        </Link>
        <Menu
          mode="horizontal"
          selectedKeys={[location.pathname]}
          items={NAV_ITEMS}
          onClick={({ key }) => navigate(key)}
          style={{ flex: 1, minWidth: 240, borderBottom: "none" }}
        />
        <Button icon={<DeleteOutlined />} onClick={() => setTakedownOpen(true)}>
          下架提交
        </Button>
      </Header>
      <Content style={{ padding: "24px 16px", maxWidth: 960, width: "100%", margin: "0 auto" }}>
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/daily" element={<DailyPage />} />
          <Route path="/about" element={<AboutPage />} />
          <Route path="*" element={<SearchPage />} />
        </Routes>
      </Content>
      <Footer style={{ textAlign: "center", background: "transparent" }}>
        <Space direction="vertical" size={0}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            本站仅索引来自公开网络的分享链接，不托管、不传输任何文件内容。
          </Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            链接有效性以网盘官方为准；如有侵权请通过「下架提交」通知，我们将尽快处理。
          </Typography.Text>
        </Space>
      </Footer>
      <TakedownModal open={takedownOpen} onClose={() => setTakedownOpen(false)} />
    </Layout>
  );
}