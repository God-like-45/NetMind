"use client";

import { useEffect, useState } from "react";
import { ServerCrash, CheckCircle, Clock, CircleAlert } from "lucide-react";
import { Sidebar } from "@/components/layout/Sidebar";
import { api, apiFetch, type HealthResponse } from "@/lib/api";

export default function SystemHealthPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checkedAt, setCheckedAt] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function check() {
      try {
        const data = await api.health.get();
        if (!cancelled) {
          setHealth(data);
          setCheckedAt(new Date().toLocaleTimeString());
          setError(null);
        }
      } catch (e) {
        if (!cancelled) {
          setError((e as Error).message || "Failed to reach the API health endpoint");
          setHealth(null);
        }
      }
    }
    check();
    const interval = setInterval(check, 5000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <h1 className="page-title">System Health</h1>
            <p className="page-subtitle">Infrastructure and application service status</p>
          </div>

          <div className="card" style={{ padding: "24px", marginBottom: "32px" }}>
            <div className="flex items-center justify-between mb-4">
              <div>
                <h2 className="text-sm font-semibold text-primary">Overall Status</h2>
                <p className="text-xs text-muted mt-1">
                  Live from <code>/api/v1/health</code>. Refreshes every 5s.
                </p>
              </div>
              {health && (
                <span
                  className={`badge ${
                    health.status === "ok"
                      ? "badge-ok"
                      : health.status === "degraded"
                        ? "badge-warning"
                        : "badge-critical"
                  }`}
                >
                  {health.status.toUpperCase()}
                </span>
              )}
            </div>

            {error && (
              <div className="flex items-center gap-3 p-4 bg-red-50 border border-red-200 rounded-md text-sm text-red-800">
                <ServerCrash className="w-5 h-5" />
                {error}
              </div>
            )}

            {health && (
              <div className="space-y-2">
                {health.dependencies.map((dep) => (
                  <div
                    key={dep.name}
                    className="flex items-center justify-between p-3 bg-gray-50 border border-gray-200 rounded-md"
                  >
                    <div className="flex items-center gap-2">
                      {dep.status === "ok" ? (
                        <CheckCircle className="w-4 h-4 text-green-600" />
                      ) : (
                        <CircleAlert className="w-4 h-4 text-amber-500" />
                      )}
                      <span className="text-sm font-medium">{dep.name}</span>
                      <span className="badge badge-neutral text-xs uppercase">{dep.status}</span>
                    </div>
                    <div className="text-xs text-muted font-mono">
                      {dep.latency_ms != null ? `${dep.latency_ms.toFixed(1)} ms` : "n/a"}
                      {dep.detail ? ` — ${dep.detail}` : ""}
                    </div>
                  </div>
                ))}
                {health.dependencies.length === 0 && (
                  <p className="text-sm text-muted">No dependencies reported.</p>
                )}
              </div>
            )}

            <div className="mt-4 pt-4 border-t flex items-center gap-2 text-xs text-muted">
              <Clock className="w-3 h-3" />
              API v{health?.version ?? "?"} • env {health?.environment ?? "?"} • last check{" "}
              {checkedAt ?? "—"}
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
