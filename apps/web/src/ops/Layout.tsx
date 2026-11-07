import { AppShell, Skeleton } from "@aurora/ui";
import { Link, NavLink, Outlet } from "react-router-dom";
import { loginUrl, logout, useMe } from "../lib/session";

/** Staff navigation, filtered by role (the BFF and services enforce the same rules). */
export const OPS_NAV = [
  { to: "/ops/fraud", label: "Fraud monitoring", roles: ["FRAUD_ANALYST", "FRAUD_SUPERVISOR", "COMPLIANCE_OFFICER"] },
  { to: "/ops/alerts", label: "Alerts & cases", roles: ["FRAUD_ANALYST", "FRAUD_SUPERVISOR"] },
  { to: "/ops/rules", label: "Rules & models", roles: ["FRAUD_ANALYST", "FRAUD_SUPERVISOR", "COMPLIANCE_OFFICER"] },
  { to: "/ops/analytics", label: "Behaviour analytics", roles: ["DATA_ANALYST"] },
  { to: "/ops/recommendations", label: "Recommendations", roles: ["DATA_ANALYST"] },
  { to: "/ops/assistant", label: "Assistant analytics", roles: ["DATA_ANALYST"] },
  { to: "/ops/audit", label: "Audit log", roles: ["COMPLIANCE_OFFICER", "FRAUD_SUPERVISOR"] },
];

export function allowedNav(roles: string[]) {
  return OPS_NAV.filter((n) => n.roles.some((r) => roles.includes(r)));
}

export function OpsLayout(props: { roles: string[] }) {
  const me = useMe();
  if (me.isPending) return <Skeleton lines={4} label="Signing you in" />;
  if (!me.data) {
    window.location.assign(loginUrl(window.location.pathname));
    return null;
  }
  if (!me.data.roles.some((r) => props.roles.includes(r))) {
    window.location.assign("/app");
    return null;
  }
  const nav = allowedNav(me.data.roles);
  return (
    <AppShell
      brand={
        <Link to="/ops" className="brand">
          Aurora Ops
        </Link>
      }
      nav={
        <ul>
          {nav.map((n) => (
            <li key={n.to}>
              <NavLink to={n.to}>{n.label}</NavLink>
            </li>
          ))}
        </ul>
      }
      actions={
        <div className="row">
          <span className="small">
            {me.data.display_name} · {me.data.roles.map((r) => r.replace(/_/g, " ").toLowerCase()).join(", ")}
          </span>
          <button type="button" className="btn ghost" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      }
    >
      <Outlet />
    </AppShell>
  );
}
