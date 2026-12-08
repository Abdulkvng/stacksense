import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Analytics } from "@vercel/analytics/react";
import { SpeedInsights } from "@vercel/speed-insights/react";
import { SiteLayout } from "./components/SiteLayout";
import { Home } from "./pages/site/Home";
import { Pricing } from "./pages/site/Pricing";
import { Docs } from "./pages/site/Docs";
import { Login } from "./pages/site/Login";
import { NotFound } from "./pages/site/NotFound";
import { Privacy } from "./pages/site/Privacy";
import "./styles.css";

// The dashboard (and its charting library) loads only after sign-in, keeping the marketing pages light.
const Dashboard = lazy(() => import("./pages/app/routes"));

// Vercel serves its analytics scripts only on the hosted site; self-hosted dashboards
// (pip install stacksense) skip them so nothing is sent anywhere.
const host = window.location.hostname;
const hosted = host === "stacksense.xyz" || host.endsWith(".stacksense.xyz") || host.endsWith(".vercel.app");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<SiteLayout />}>
          <Route index element={<Home />} />
          <Route path="pricing" element={<Pricing />} />
          <Route path="docs" element={<Docs />} />
          <Route path="privacy" element={<Privacy />} />
          <Route path="*" element={<NotFound />} />
        </Route>
        <Route path="login" element={<Login />} />
        <Route
          path="dashboard/*"
          element={<Suspense fallback={null}><Dashboard /></Suspense>}
        />
      </Routes>
    </BrowserRouter>
    {hosted && <Analytics />}
    {hosted && <SpeedInsights />}
  </StrictMode>,
);
