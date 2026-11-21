import React from "react";
import { Brain, Activity, TrendingUp, AlertCircle, Info } from "lucide-react";
import { Sidebar } from "@/components/layout/Sidebar";

export default function PredictionsPage() {
  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <h1 className="page-title">Model Inference & Predictions</h1>
            <p className="page-subtitle">Anomaly forecasting based on generated evaluation dataset</p>
          </div>

          <div className="grid-3 mb-8">
            <div className="card" style={{ padding: '24px' }}>
              <div className="flex items-center text-muted mb-2">
                <TrendingUp className="w-4 h-4 mr-2" />
                <span className="text-sm font-medium uppercase tracking-wider">High Risk Devices</span>
              </div>
              <div className="text-3xl font-bold text-primary">N/A</div>
              <p className="text-sm text-muted mt-2">Live inference offline</p>
            </div>
            <div className="card" style={{ padding: '24px' }}>
              <div className="flex items-center text-muted mb-2">
                <Activity className="w-4 h-4 mr-2" />
                <span className="text-sm font-medium uppercase tracking-wider">Validation Accuracy</span>
              </div>
              <div className="text-3xl font-bold text-primary">N/A</div>
              <p className="text-sm text-muted mt-2">Evaluation dataset: Synthetic (14-day)</p>
            </div>
            <div className="card" style={{ padding: '24px' }}>
              <div className="flex items-center text-muted mb-2">
                <Brain className="w-4 h-4 mr-2" />
                <span className="text-sm font-medium uppercase tracking-wider">Registered Models</span>
              </div>
              <div className="text-3xl font-bold text-primary">3</div>
              <p className="text-sm text-muted mt-2">IsolationForest, RandomForest, HistGradientBoosting</p>
            </div>
          </div>

          <div className="flex items-center gap-2 mb-4">
            <h2 className="text-lg font-bold text-primary">Upcoming Risk Forecast</h2>
            <span className="badge badge-neutral">Simulation Environment</span>
          </div>
          
          <div className="card" style={{ padding: '24px' }}>
            <div className="space-y-4">
              <div className="flex items-center justify-between p-4 bg-red-50 border border-red-100 rounded-md">
                <div className="flex items-center gap-3">
                  <AlertCircle className="w-5 h-5 text-red-600" />
                  <div>
                    <p className="font-semibold text-gray-900">core-rtr-02</p>
                    <p className="text-sm text-gray-600">Predicted memory exhaustion within 4 hours</p>
                    <div className="mt-1 flex items-center gap-1 text-xs text-gray-500">
                      <Info className="w-3 h-3" /> Source: Demo Telemetry (RandomForest) | 2026-10-01
                    </div>
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-xl font-bold text-red-700">89%</div>
                  <div className="text-xs font-semibold text-red-600 uppercase">Probability</div>
                </div>
              </div>

              <div className="flex items-center justify-between p-4 bg-yellow-50 border border-yellow-100 rounded-md">
                <div className="flex items-center gap-3">
                  <AlertCircle className="w-5 h-5 text-yellow-600" />
                  <div>
                    <p className="font-semibold text-gray-900">edge-sw-14</p>
                    <p className="text-sm text-gray-600">BGP flap anomaly detected in training window</p>
                    <div className="mt-1 flex items-center gap-1 text-xs text-gray-500">
                      <Info className="w-3 h-3" /> Source: Demo Telemetry (IsolationForest) | 2026-10-01
                    </div>
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-xl font-bold text-yellow-700">64%</div>
                  <div className="text-xs font-semibold text-yellow-600 uppercase">Probability</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
