import { AppShell, Avatar, BrandMark, Icon, type IconName, Skeleton } from "@aurora/ui";
import { Link, NavLink, Outlet } from "react-router-dom";
import { loginUrl, logout, useMe } from "../lib/session";

/** Staff navigation, filtered by role (the BFF and services enforce the same rules). */
export const OPS_NAV = [
  {
    to: "/ops/fraud",
    icon: "activity" as IconName,
    label: "Fraud monitoring",
    roles: ["FRAUD_ANALYST", "FRAUD_SUPERVISOR", "COMPLIANCE_OFFICER"],
  },
  {
    to: "/ops/alerts",
    icon: "bell" as IconName,
    label: "Alerts & cases",
    roles: ["FRAUD_ANALYST", "FRAUD_SUPERVISOR"],
  },
  {
    to: "/ops/rules",
    icon: "sliders" as IconName,
    label: "Rules & models",
    roles: ["FRAUD_ANALYST", "FRAUD_SUPERVISOR", "COMPLIANCE_OFFICER"],
  },
  { to: "/ops/analytics", icon: "chart" as IconName, label: "Behaviour analytics", roles: ["DATA_ANALYST"] },
  { to: "/ops/recommendations", icon: "star" as IconName, label: "Recommendations", roles: ["DATA_ANALYST"] },
  { to: "/ops/assistant", icon: "message" as IconName, label: "Assistant analytics", roles: ["DATA_ANALYST"] },
  { to: "/ops/audit", icon: "file" as IconName, label: "Audit log", roles: ["COMPLIANCE_OFFICER", "FRAUD_SUPERVISOR"] },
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
      variant="ops"
      brand={
        <Link to="/ops" className="brand">
          <BrandMark />
          <span>Aurora Ops</span>
        </Link>
      }
      nav={
        <ul>
          {nav.map((n) => (
            <li key={n.to}>
              <NavLink to={n.to}>
                <Icon name={n.icon} />
                <span>{n.label}</span>
              </NavLink>
            </li>
          ))}
        </ul>
      }
      actions={
        <div className="row">
          <span className="user-chip">
            <Avatar name={me.data.display_name} />
            <span className="user-name">
              {me.data.display_name} · {me.data.roles.map((r) => r.replace(/_/g, " ").toLowerCase()).join(", ")}
            </span>
          </span>
          <button type="button" className="btn ghost" onClick={() => void logout()}>
            <Icon name="logout" size={18} />
            Sign out
          </button>
        </div>
      }
    >
      <Outlet />
    </AppShell>
  );
}
