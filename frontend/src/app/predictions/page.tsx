"use client";

import React, { useEffect, useState } from "react";
import { Brain, Activity, TrendingUp } from "lucide-react";
import { Sidebar } from "@/components/layout/Sidebar";
import { apiFetch } from "@/lib/api";

type ModelHealth = {
  model_name: string;
  version: string;
  algorithm: string;
  features: string[];
  training_dataset: string;
  evaluation_metrics: Record<string, unknown>;
  last_trained: string | null;
  last_deployed: string | null;
  inference_latency: number | null;
  error_rate: number | null;
  drift_status: string;
  data_available: boolean;
};

type ActiveAnomaly = {
  id: string;
  title: string;
  status: string;
  severity: string;
  entity_id: string;
  triggering_metric: string | null;
  observed_value: number | null;
  model_version: string | null;
  created_at: string;
};

export default function PredictionsPage() {
  const [models, setModels] = useState<ModelHealth[]>([]);
  const [risks, setRisks] = useState<ActiveAnomaly[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        // The predictions endpoints are POST-only (score one reading on demand), so the
        // live "active anomalies" list is the detected-incident queue instead.
        const [modelsRes, incidentsRes] = await Promise.allSettled([
          apiFetch<ModelHealth[]>('/api/v1/models'),
          apiFetch<ActiveAnomaly[]>('/api/v1/incidents?status=DETECTED'),
        ]);

        if (modelsRes.status === 'fulfilled') setModels(modelsRes.value);
        if (incidentsRes.status === 'fulfilled') setRisks(incidentsRes.value);
      } catch (e: any) {
        setError(e.message || 'Failed to load predictions data');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, []);

  const accuracy = models.length > 0
    ? Math.round((models.filter(m => m.drift_status === 'Stable').length / models.length) * 100)
    : null;

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <h1 className="page-title">Model Inference & Predictions</h1>
            <p className="page-subtitle">Live anomaly detection and failure risk scoring from the MLflow Model Registry</p>
          </div>

          {loading && (
            <div className="p-8 text-center text-gray-500">Loading model data...</div>
          )}
          {!loading && error && (
            <div className="p-8 text-center text-red-500">{error}</div>
          )}

          {!loading && (
            <>
              <div className="grid-3 mb-8">
                <div className="card" style={{ padding: '24px' }}>
                  <div className="flex items-center text-muted mb-2">
                    <TrendingUp className="w-4 h-4 mr-2" />
                    <span className="text-sm font-medium uppercase tracking-wider">High Risk Devices</span>
                  </div>
                  <div className="text-3xl font-bold text-primary">{risks.length}</div>
                  <p className="text-sm text-muted mt-2">Devices currently flagged as anomalous</p>
                </div>
                <div className="card" style={{ padding: '24px' }}>
                  <div className="flex items-center text-muted mb-2">
                    <Activity className="w-4 h-4 mr-2" />
                    <span className="text-sm font-medium uppercase tracking-wider">Stable Models</span>
                  </div>
                  <div className="text-3xl font-bold text-primary">{accuracy ?? '--'}%</div>
                  <p className="text-sm text-muted mt-2">Models without detected drift</p>
                </div>
                <div className="card" style={{ padding: '24px' }}>
                  <div className="flex items-center text-muted mb-2">
                    <Brain className="w-4 h-4 mr-2" />
                    <span className="text-sm font-medium uppercase tracking-wider">Registered Models</span>
                  </div>
                  <div className="text-3xl font-bold text-primary">{models.length}</div>
                  <p className="text-sm text-muted mt-2">
                    {models.length > 0 ? models[0].algorithm : 'No models'}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 mb-4">
                <h2 className="text-lg font-bold text-primary">Model Health</h2>
                <span className={`badge ${models.length > 0 ? 'badge-neutral' : 'badge-neutral'}`}>
                  {models.length > 0 ? 'Live from MLflow' : 'No data'}
                </span>
              </div>

              {models.length > 0 ? (
                <div className="space-y-3 mb-8">
                  {models.map((m) => (
                    <div key={m.model_name} className="card p-4 border border-gray-200">
                      <div className="flex justify-between items-start mb-2">
                        <div className="font-semibold text-primary">{m.model_name}</div>
                        <span className={`badge ${m.drift_status === 'Stable' ? 'badge-ok' : 'badge-warning'}`}>
                          {m.drift_status}
                        </span>
                      </div>
                      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm text-muted">
                        <div>
                          <div className="text-xs font-medium uppercase">Version</div>
                          <div className="font-mono text-xs">{m.version}</div>
                        </div>
                        <div>
                          <div className="text-xs font-medium uppercase">Algorithm</div>
                          <div className="text-xs">{m.algorithm}</div>
                        </div>
                        <div>
                          <div className="text-xs font-medium uppercase">Avg Latency</div>
                          <div className="text-xs">{m.inference_latency != null ? `${m.inference_latency.toFixed(2)} ms` : 'N/A'}</div>
                        </div>
                        <div>
                          <div className="text-xs font-medium uppercase">Last Trained</div>
                          <div className="text-xs">{m.last_trained ? new Date(m.last_trained).toLocaleDateString() : 'N/A'}</div>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="card p-8 text-center text-gray-500 mb-8">
                  No model health records found. Train models and run drift checks to see metrics here.
                </div>
              )}

              <div className="flex items-center gap-2 mb-4">
                <h2 className="text-lg font-bold text-primary">Active Anomaly Alerts</h2>
                <span className={`badge ${risks.length > 0 ? 'badge-warning' : 'badge-ok'}`}>
                  {risks.length} active
                </span>
              </div>

              {risks.length > 0 ? (
                <div className="overflow-hidden rounded border border-gray-200">
                  <table className="w-full text-left">
                    <thead>
                      <tr>
                        <th className="p-3 text-xs uppercase text-muted">Device</th>
                        <th className="p-3 text-xs uppercase text-muted">Status</th>
                        <th className="p-3 text-xs uppercase text-muted">Metric</th>
                        <th className="p-3 text-xs uppercase text-muted">Observed Value</th>
                        <th className="p-3 text-xs uppercase text-muted">Detector</th>
                      </tr>
                    </thead>
                    <tbody>
                      {risks.map((r) => (
                        <tr key={r.id} className="border-b border-gray-100 hover:bg-gray-50">
                          <td className="p-3 font-medium">
                            {r.entity_id}
                            <div className="text-xs text-muted mt-1">{r.title}</div>
                          </td>
                          <td className="p-3"><span className="badge badge-error">{r.status}</span></td>
                          <td className="p-3 text-muted font-mono text-xs">{r.triggering_metric || 'N/A'}</td>
                          <td className="p-3">{r.observed_value != null ? r.observed_value.toFixed(2) : 'N/A'}</td>
                          <td className="p-3 text-muted font-mono text-xs">{r.model_version || 'N/A'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="card p-8 text-center text-gray-500">
                  No active anomalies detected.
                </div>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  );
}
