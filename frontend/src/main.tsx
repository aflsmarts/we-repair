import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter, Route, Routes } from "react-router-dom";
import "./index.css";
import { Layout } from "./components/Layout";
import { AppProvider } from "./lib/store";
import { AssistantPage } from "./pages/Assistant";
import { Dashboard } from "./pages/Dashboard";
import { IssuesPage } from "./pages/Issues";
import { MonitorPage } from "./pages/Monitor";
import { ReportsPage } from "./pages/Reports";
import { ScanPage } from "./pages/Scan";
import { SettingsPage } from "./pages/Settings";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppProvider>
      <HashRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Dashboard />} />
            <Route path="scan" element={<ScanPage />} />
            <Route path="issues" element={<IssuesPage />} />
            <Route path="monitor" element={<MonitorPage />} />
            <Route path="assistant" element={<AssistantPage />} />
            <Route path="reports" element={<ReportsPage />} />
            <Route path="settings" element={<SettingsPage />} />
          </Route>
        </Routes>
      </HashRouter>
    </AppProvider>
  </StrictMode>,
);
