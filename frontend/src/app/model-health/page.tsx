"use client";

import React, { useEffect, useState } from "react";
import { Activity, ShieldAlert, Cpu, Info, Search } from "lucide-react";
import { Sidebar } from "@/components/layout/Sidebar";
import { apiFetch } from "@/lib/api";

interface DriftDetails {
  h0: string;
  statistic: number;
  p_value: number;
  reference_window: string;
  current_window: string;
  threshold: number;
  description: string;
}

interface ModelDetails {
  model_name: string;
  version: string;
  algorithm: string;
  features: string[];
  training_dataset: string;
  evaluation_metrics: Record<string, any>;
  last_trained: string;
  last_deployed: string;
  inference_latency: number;
  error_rate: number;
  drift_status: string;
  drift_details?: DriftDetails;
  data_available?: boolean;
}

export default function ModelHealthPage() {
  const [models, setModels] = useState<ModelDetails[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedModel, setSelectedModel] = useState<ModelDetails | null>(null);

  useEffect(() => {
    async function fetchModels() {
      try {
        // Correct path is /api/v1/models/models (router prefix + route). The previous
        // relative '/api/v1/models' hit the Next server, not the backend.
        const data = await apiFetch<ModelDetails[]>('/api/v1/models/models');
        setModels(data);
        if (data.length > 0) {
          setSelectedModel(data[0]);
        }
      } catch (e) {
        console.error("Failed to fetch models", e);
      } finally {
        setLoading(false);
      }
    }
    fetchModels();
  }, []);

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <h1 className="page-title">Model Health & Drift</h1>
            <p className="page-subtitle">Monitor ML operational metrics and model decay</p>
          </div>

          {loading ? (
            <p>Loading...</p>
          ) : (
            <div className="flex flex-col gap-6">
              <div className="flex gap-4">
                <div className="w-1/3">
                  <div className="card" style={{ padding: '16px' }}>
                    <h2 className="text-sm font-semibold mb-4 text-primary">Models</h2>
                    <ul className="space-y-2">
                      {models.map(m => (
                        <li 
                          key={`${m.model_name}-${m.version}`}
                          className={`p-3 rounded cursor-pointer ${selectedModel?.model_name === m.model_name ? 'bg-blue-50 border border-blue-200' : 'hover:bg-gray-50 border border-transparent'}`}
                          onClick={() => setSelectedModel(m)}
                        >
                          <div className="font-medium text-sm">{m.model_name}</div>
                          <div className="text-xs text-gray-500">v{m.version} - {m.drift_status}</div>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>

                <div className="w-2/3">
                  {selectedModel ? (
                    <div className="space-y-6">
                      <div className="card" style={{ padding: '24px' }}>
                        <h2 className="text-lg font-semibold mb-4 border-b pb-2">Model Details: {selectedModel.model_name} (v{selectedModel.version})</h2>
                        <div className="grid grid-cols-2 gap-4 text-sm">
                          <div><span className="text-gray-500 block">Algorithm</span> <span className="font-medium">{selectedModel.algorithm}</span></div>
                          <div><span className="text-gray-500 block">Training Dataset</span> <span className="font-medium">{selectedModel.training_dataset}</span></div>
                          <div><span className="text-gray-500 block">Last Trained</span> <span className="font-medium">{new Date(selectedModel.last_trained).toLocaleString()}</span></div>
                          <div><span className="text-gray-500 block">Last Deployed</span> <span className="font-medium">{new Date(selectedModel.last_deployed).toLocaleString()}</span></div>
                        </div>
                        <div className="mt-4">
                          <span className="text-gray-500 block text-sm">Features</span>
                          <div className="flex flex-wrap gap-2 mt-1">
                            {selectedModel.features.map(f => (
                              <span key={f} className="badge badge-neutral text-xs">{f}</span>
                            ))}
                          </div>
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-6">
                        <div className="card" style={{ padding: '24px' }}>
                          <h2 className="text-sm font-semibold text-primary uppercase tracking-wider mb-4 flex items-center gap-2">
                            <Activity className="w-4 h-4" /> Drift Status: {selectedModel.drift_status}
                          </h2>
                          {selectedModel.drift_details ? (
                            <div className="space-y-3 text-sm">
                              <p className="text-gray-700 bg-gray-50 p-2 rounded italic text-xs">{selectedModel.drift_details.description}</p>
                              <div><span className="text-gray-500">Null Hypothesis (H0):</span> {selectedModel.drift_details.h0}</div>
                              <div className="grid grid-cols-2 gap-2 mt-2">
                                <div><span className="text-gray-500">Statistic:</span> {selectedModel.drift_details.statistic.toFixed(4)}</div>
                                <div><span className="text-gray-500">p-value:</span> {selectedModel.drift_details.p_value.toFixed(4)}</div>
                                <div><span className="text-gray-500">Threshold:</span> {selectedModel.drift_details.threshold}</div>
                              </div>
                              <div className="mt-2 text-xs text-gray-500">
                                <p>Reference: {selectedModel.drift_details.reference_window}</p>
                                <p>Current: {selectedModel.drift_details.current_window}</p>
                              </div>
                            </div>
                          ) : (
                            <p className="text-sm text-gray-500">No drift details available.</p>
                          )}
                        </div>

                        <div className="card" style={{ padding: '24px' }}>
                          <h2 className="text-sm font-semibold text-primary uppercase tracking-wider mb-4 flex items-center gap-2">
                            <Cpu className="w-4 h-4" /> Inference Performance
                          </h2>
                          <div className="space-y-4">
                            <div className="flex justify-between items-center pb-3 border-b border-gray-100">
                              <span className="text-sm text-gray-500">Average Latency</span>
                              <span className="text-sm font-bold">{selectedModel.inference_latency.toFixed(2)} ms</span>
                            </div>
                            <div className="flex justify-between items-center pb-3 border-b border-gray-100">
                              <span className="text-sm text-gray-500">Error Rate</span>
                              <span className="text-sm font-bold">{(selectedModel.error_rate * 100).toFixed(2)}%</span>
                            </div>
                            <div className="mt-4">
                              <span className="text-sm text-gray-500 block mb-2">Evaluation Metrics</span>
                              {Object.entries(selectedModel.evaluation_metrics).map(([k, v]) => (
                                <div key={k} className="flex justify-between text-xs py-1">
                                  <span>{k}</span>
                                  <span className="font-medium">{v}</span>
                                </div>
                              ))}
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="card flex items-center justify-center p-8 text-gray-500">
                      Select a model to view details
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
