import { Route, Routes } from "react-router-dom";
import { AppLayout } from "./AppLayout";
import { Overview } from "./Overview";
import { Requests } from "./Requests";
import { Insights } from "./Insights";
import { Keys } from "./Keys";
import { Settings } from "./Settings";
import { Savings } from "./Savings";
import { Budgets } from "./Budgets";
import { Billed } from "./Billed";
import { Customers } from "./Customers";
import { Docs } from "../site/Docs";

export default function DashboardRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<Overview />} />
        <Route path="requests" element={<Requests />} />
        <Route path="insights" element={<Insights />} />
        <Route path="savings" element={<Savings />} />
        <Route path="budgets" element={<Budgets />} />
        <Route path="billed" element={<Billed />} />
        <Route path="customers" element={<Customers />} />
        <Route path="keys" element={<Keys />} />
        <Route path="settings" element={<Settings />} />
        <Route path="docs" element={<Docs inApp />} />
        <Route path="*" element={<Overview />} />
      </Route>
    </Routes>
  );
}
