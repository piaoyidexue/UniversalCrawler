// 路由骨架：/login 公开，其余页面均需登录态（RequireAuth 守卫）。
// 业务页面懒加载分包，首屏不加载图表等重依赖。
import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Spin } from "antd";

import { useAuth } from "./auth/AuthContext";
import MainLayout from "./layouts/MainLayout";
import LoginPage from "./pages/LoginPage";

const ContentsPage = lazy(() => import("./pages/ContentsPage"));
const AdvisorPage = lazy(() => import("./pages/AdvisorPage"));
const DashboardPage = lazy(() => import("./pages/DashboardPage"));
const GaokaoDataPage = lazy(() => import("./pages/GaokaoDataPage"));
const PagesPage = lazy(() => import("./pages/PagesPage"));
const QuickSearchPage = lazy(() => import("./pages/QuickSearchPage"));
const SchedulesPage = lazy(() => import("./pages/SchedulesPage"));
const SharePlanPage = lazy(() => import("./pages/SharePlanPage"));
const SystemPage = lazy(() => import("./pages/SystemPage"));
const TaskDetailPage = lazy(() => import("./pages/TaskDetailPage"));
const TasksPage = lazy(() => import("./pages/TasksPage"));

function PageLoading() {
  return (
    <div style={{ display: "flex", justifyContent: "center", padding: 80 }}>
      <Spin size="large" />
    </div>
  );
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { isAuthenticated } = useAuth();
  const location = useLocation();
  if (!isAuthenticated) {
    // 记录来源路径，登录成功后回跳
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }
  return <>{children}</>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      {/* 志愿方案分享页：公开可读，无需登录 */}
      <Route
        path="/share/plan/:token"
        element={
          <Suspense fallback={<PageLoading />}>
            <SharePlanPage />
          </Suspense>
        }
      />
      <Route
        path="/"
        element={
          <RequireAuth>
            <MainLayout />
          </RequireAuth>
        }
      >
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route
          path="dashboard"
          element={
            <Suspense fallback={<PageLoading />}>
              <DashboardPage />
            </Suspense>
          }
        />
        <Route
          path="tasks"
          element={
            <Suspense fallback={<PageLoading />}>
              <TasksPage />
            </Suspense>
          }
        />
        <Route
          path="tasks/:taskId"
          element={
            <Suspense fallback={<PageLoading />}>
              <TaskDetailPage />
            </Suspense>
          }
        />
        <Route
          path="pages"
          element={
            <Suspense fallback={<PageLoading />}>
              <PagesPage />
            </Suspense>
          }
        />
        <Route
          path="contents"
          element={
            <Suspense fallback={<PageLoading />}>
              <ContentsPage />
            </Suspense>
          }
        />
        <Route
          path="gaokao"
          element={
            <Suspense fallback={<PageLoading />}>
              <GaokaoDataPage />
            </Suspense>
          }
        />
        <Route
          path="quick-search"
          element={
            <Suspense fallback={<PageLoading />}>
              <QuickSearchPage />
            </Suspense>
          }
        />
        <Route
          path="advisor"
          element={
            <Suspense fallback={<PageLoading />}>
              <AdvisorPage />
            </Suspense>
          }
        />
        <Route
          path="system"
          element={
            <Suspense fallback={<PageLoading />}>
              <SystemPage />
            </Suspense>
          }
        />
        <Route
          path="schedules"
          element={
            <Suspense fallback={<PageLoading />}>
              <SchedulesPage />
            </Suspense>
          }
        />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  );
}
