import React from "react";
import { ServerCrash, CheckCircle, Clock } from "lucide-react";
import { Sidebar } from "@/components/layout/Sidebar";

export default function SystemHealthPage() {
  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <h1 className="page-title">System Health</h1>
            <p className="page-subtitle">Infrastructure and application service status</p>
          </div>

          <div className="grid-4 mb-8">
            {['Backend API', 'Kafka Broker', 'PostgreSQL', 'Qdrant Vector DB'].map(service => (
              <div key={service} className="card" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px' }}>
                <span className="font-medium text-sm text-primary">{service}</span>
                <CheckCircle className="w-5 h-5 text-success" />
              </div>
            ))}
          </div>

          <div className="card" style={{ padding: '24px' }}>
            <h2 className="text-sm font-semibold text-primary uppercase tracking-wider mb-4">OpenTelemetry Metrics</h2>
            <div className="space-y-4">
              <div className="flex justify-between items-center pb-3 border-b border-gray-100">
                <span className="text-sm text-secondary">Total API Requests (24h)</span>
                <span className="text-sm font-bold text-muted">N/A</span>
              </div>
              <div className="flex justify-between items-center pb-3 border-b border-gray-100">
                <span className="text-sm text-secondary">Error Rate (5xx)</span>
                <span className="text-sm font-bold text-muted">N/A</span>
              </div>
              <div className="flex justify-between items-center">
                <span className="text-sm text-secondary">Avg Uptime (90 Days)</span>
                <span className="text-sm font-bold text-muted">N/A</span>
              </div>
            </div>
            <div className="mt-4 pt-4 border-t border-gray-100 flex items-center gap-2 text-xs text-muted">
              <Clock className="w-3 h-3" /> Data provenance: Live metrics not yet configured in Phase 2
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
