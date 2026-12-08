// 后台主框架：左侧菜单 + 顶部用户区，内容区渲染子路由（Outlet）。
import {
  DashboardOutlined,
  DatabaseOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  LogoutOutlined,
  ScheduleOutlined,
  SearchOutlined,
  SettingOutlined,
  SolutionOutlined,
  UnorderedListOutlined,
} from "@ant-design/icons";
import { Avatar, Dropdown, Layout, Menu, theme } from "antd";
import { Outlet, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";

const { Header, Sider, Content } = Layout;

const MENU_ITEMS = [
  { key: "/dashboard", icon: <DashboardOutlined />, label: "仪表盘" },
  { key: "/tasks", icon: <UnorderedListOutlined />, label: "任务管理" },
  { key: "/schedules", icon: <ScheduleOutlined />, label: "调度计划" },
  { key: "/pages", icon: <FileSearchOutlined />, label: "页面快照" },
  { key: "/contents", icon: <FileTextOutlined />, label: "解析与内容库" },
  { key: "/gaokao", icon: <DatabaseOutlined />, label: "志愿填报数据" },
  { key: "/quick-search", icon: <SearchOutlined />, label: "快速查找" },
  { key: "/advisor", icon: <SolutionOutlined />, label: "志愿填报助手" },
  { key: "/system", icon: <SettingOutlined />, label: "系统运维" },
];

export default function MainLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const { logout } = useAuth();
  const {
    token: { colorBgContainer, colorBgLayout },
  } = theme.useToken();

  // 选中项按路径前缀匹配（/tasks/12 应高亮 /tasks）
  const selectedKey =
    MENU_ITEMS.map((i) => i.key)
      .filter((key) => location.pathname === key || location.pathname.startsWith(`${key}/`))
      .sort((a, b) => b.length - a.length)[0] ?? "/dashboard";

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Sider theme="dark" width={208}>
        <div
          style={{
            height: 56,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            color: "#fff",
            fontSize: 15,
            fontWeight: 600,
            letterSpacing: 0.5,
          }}
        >
          UniversalCrawler
        </div>
        <Menu
          theme="dark"
          mode="inline"
          items={MENU_ITEMS}
          selectedKeys={[selectedKey]}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>
      <Layout>
        <Header
          style={{
            background: colorBgContainer,
            padding: "0 24px",
            display: "flex",
            justifyContent: "flex-end",
            alignItems: "center",
            boxShadow: "0 1px 4px rgba(0, 21, 41, 0.08)",
            zIndex: 1,
          }}
        >
          <Dropdown
            menu={{
              items: [
                {
                  key: "logout",
                  icon: <LogoutOutlined />,
                  label: "退出登录",
                  onClick: handleLogout,
                },
              ],
            }}
          >
            <span style={{ cursor: "pointer", display: "flex", alignItems: "center", gap: 8 }}>
              <Avatar size="small" style={{ background: "#1677ff" }}>
                A
              </Avatar>
              <span>admin</span>
            </span>
          </Dropdown>
        </Header>
        <Content style={{ padding: 24, background: colorBgLayout }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
