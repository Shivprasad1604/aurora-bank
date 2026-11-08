import { Skeleton } from "@aurora/ui";
import { lazy, Suspense, type ReactNode } from "react";
import { createBrowserRouter, Navigate, type RouteObject } from "react-router-dom";
import { CustomerLayout } from "./customer/Layout";
import { STAFF_ROLES, useMe, loginUrl } from "./lib/session";
import { OpsLayout } from "./ops/Layout";

const page = (load: () => Promise<{ default: () => ReactNode }>) => {
  const C = lazy(load);
  return (
    <Suspense fallback={<Skeleton lines={6} />}>
      <C />
    </Suspense>
  );
};

function Landing() {
  const me = useMe();
  if (me.isPending) return <Skeleton lines={3} />;
  if (!me.data) {
    window.location.assign(loginUrl("/app"));
    return null;
  }
  return <Navigate to={me.data.roles.includes("CUSTOMER") ? "/app" : "/ops"} replace />;
}

/** The route table (also mounted in a memory router by the page tests). */
export const routes: RouteObject[] = [
  { path: "/", element: <Landing /> },
  {
    path: "/app",
    element: <CustomerLayout />,
    children: [
      { index: true, element: page(() => import("./customer/Home")) },
      { path: "transactions", element: page(() => import("./customer/Transactions")) },
      { path: "payees", element: page(() => import("./customer/Payees")) },
      { path: "transfer", element: page(() => import("./customer/Transfer")) },
      { path: "security", element: page(() => import("./customer/Security")) },
      { path: "products", element: page(() => import("./customer/Products")) },
      { path: "products/loans", element: page(() => import("./customer/Products")) },
      { path: "assistant", element: page(() => import("./customer/AssistantPage")) },
      { path: "privacy", element: page(() => import("./customer/Privacy")) },
    ],
  },
  {
    path: "/ops",
    element: <OpsLayout roles={STAFF_ROLES} />,
    children: [
      { index: true, element: page(() => import("./ops/OpsHome")) },
      { path: "fraud", element: page(() => import("./ops/FraudMonitoring")) },
      { path: "alerts", element: page(() => import("./ops/AlertQueue")) },
      { path: "cases/:caseId", element: page(() => import("./ops/CaseView")) },
      { path: "rules", element: page(() => import("./ops/RulesModels")) },
      { path: "analytics", element: page(() => import("./ops/BehaviourAnalytics")) },
      { path: "recommendations", element: page(() => import("./ops/RecoPerformance")) },
      { path: "assistant", element: page(() => import("./ops/AssistantAnalytics")) },
      { path: "audit", element: page(() => import("./ops/AuditLog")) },
    ],
  },
  { path: "*", element: <Navigate to="/" replace /> },
];

export const router = createBrowserRouter(routes);
