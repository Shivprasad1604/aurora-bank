import { Navigate } from "react-router-dom";
import { useMe } from "../lib/session";
import { allowedNav } from "./Layout";

export default function OpsHome() {
  const me = useMe();
  const first = allowedNav(me.data?.roles ?? [])[0];
  return <Navigate to={first?.to ?? "/"} replace />;
}
