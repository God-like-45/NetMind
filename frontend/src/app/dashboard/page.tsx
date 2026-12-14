"use client"

import { useState, useEffect } from 'react'
import { Sidebar } from '@/components/layout/Sidebar'
import { TopologyViewer } from '@/components/dashboard/TopologyViewer'
import { apiFetch, type HealthResponse } from '@/lib/api'

export default function DashboardPage() {
  const [activeIncidents, setActiveIncidents] = useState<number | string>('--');
  const [openAnomalies, setOpenAnomalies] = useState<number | string>('--');
  const [pendingApprovals, setPendingApprovals] = useState<number | string>('--');
  const [monitoredDevices, setMonitoredDevices] = useState<number | string>('--');
  const [health, setHealth] = useState<HealthResponse | null>(null);

  useEffect(() => {
    // Fetch live data every 2 seconds
    const interval = setInterval(async () => {
      try {
        // apiFetch attaches the bearer token and redirects to /login on a 401.
        const data = await apiFetch<any[]>('/api/v1/incidents');
        const active = data.filter((i: any) => i.status !== 'CLOSED' && i.status !== 'RESOLVED' && i.status !== 'MITIGATED');
        setActiveIncidents(active.length);

        const anomalies = data.filter((i: any) => i.status === 'DETECTED' || i.status === 'INVESTIGATING');
        setOpenAnomalies(anomalies.length);

        const pending = data.filter((i: any) => i.status === 'CONFIRMED');
        setPendingApprovals(pending.length);

        const devData = await apiFetch<any[]>('/api/v1/network/devices');
        setMonitoredDevices(devData.length);

        // Best-effort: a health failure should not blank the rest of the dashboard.
        try {
          setHealth(await apiFetch<HealthResponse>('/api/v1/health'));
        } catch {
          setHealth(null);
        }
      } catch (err) {
        console.error("Error fetching live data", err);
      }
    }, 2000);

    return () => clearInterval(interval);
  }, []);

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <div>
                <h1 className="page-title">Dashboard</h1>
                <p className="page-subtitle">
                  System status and network operations overview
                </p>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <div className="status-dot ok" />
                <span style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', fontFamily: 'var(--font-mono)' }}>
                  API Online
                </span>
              </div>
            </div>
          </div>

          {/* Clean, minimalist Phase 2 banner (No gradients!) */}
          <div style={{
            padding: '16px',
            background: 'var(--color-bg-elevated)',
            border: '1px solid var(--color-border)',
            borderRadius: 'var(--radius-md)',
            marginBottom: '32px',
            display: 'flex',
            alignItems: 'flex-start',
            gap: '12px',
          }}>
            <span className="badge badge-ok" style={{ flexShrink: 0, marginTop: '2px' }}>
              Phase 2 Active
            </span>
            <div>
              <p style={{ fontSize: 'var(--text-sm)', color: 'var(--color-text-primary)', margin: 0 }}>
                Live telemetry ingestion and basic anomaly detection are now online. 
                Data is actively streaming from Kafka.
              </p>
            </div>
          </div>

          {/* Live Metrics */}
          <div className="grid-4" style={{ marginBottom: '32px' }}>
            <div className="card" style={{ padding: '20px' }}>
              <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '8px', fontWeight: 600 }}>
                Active Incidents
              </div>
              <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono)', letterSpacing: '-0.02em' }}>
                {activeIncidents}
              </div>
              <div style={{ marginTop: '8px' }}>
                <span className="badge badge-critical">LIVE</span>
              </div>
            </div>

            <div className="card" style={{ padding: '20px' }}>
              <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '8px', fontWeight: 600 }}>
                Open Anomalies
              </div>
              <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono)', letterSpacing: '-0.02em' }}>
                {openAnomalies}
              </div>
              <div style={{ marginTop: '8px' }}>
                <span className="badge badge-warning">LIVE</span>
              </div>
            </div>

            <div className="card" style={{ padding: '20px' }}>
              <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '8px', fontWeight: 600 }}>
                Devices Monitored
              </div>
              <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono)', letterSpacing: '-0.02em' }}>
                {monitoredDevices}
              </div>
              <div style={{ marginTop: '8px' }}>
                <span className="badge badge-ok">ONLINE</span>
              </div>
            </div>

            <div className="card" style={{ padding: '20px' }}>
              <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '8px', fontWeight: 600 }}>
                Pending Approvals
              </div>
              <div style={{ fontSize: 'var(--text-2xl)', fontWeight: 700, color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono)', letterSpacing: '-0.02em' }}>
                {pendingApprovals}
              </div>
              <div style={{ marginTop: '8px' }}>
                <span className="badge badge-info">Awaiting Review</span>
              </div>
            </div>
          </div>

          <div className="grid-2" style={{ marginBottom: '32px', gap: '24px' }}>
            <div className="card">
              <div className="card-header">
                <span className="card-title">Infrastructure Health</span>
                <span className={`badge ${health?.status === 'ok' ? 'badge-ok' : 'badge-warning'}`}>
                  {health ? `Live: ${health.status}` : 'Unreachable'}
                </span>
              </div>
              <SystemHealthPanel health={health} />
            </div>

            <div className="card" style={{ padding: '24px' }}>
              <TopologyViewer />
            </div>
          </div>
        </div>
      </main>
    </div>
  )
}

function SystemHealthPanel({ health }: { health: HealthResponse | null }) {
  if (!health) {
    return (
      <div>
        <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', marginBottom: '16px', fontFamily: 'var(--font-mono)' }}>
          Health endpoint not reachable. Check that the backend is running.
        </p>
      </div>
    )
  }

  return (
    <div>
      <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', marginBottom: '16px', fontFamily: 'var(--font-mono)' }}>
        Live from <code>/api/v1/health</code> &mdash; API v{health.version}, {health.environment}
      </p>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
        {health.dependencies.map((dep) => (
          <div key={dep.name} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', background: 'var(--color-bg-elevated)', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <div className={`status-dot ${dep.status === 'ok' ? 'ok' : 'error'}`} />
              <span style={{ fontSize: 'var(--text-sm)', color: 'var(--color-text-secondary)', fontWeight: 500 }}>
                {dep.name}
              </span>
            </div>
            <code style={{ fontSize: '10px', color: 'var(--color-text-muted)' }}>
              {dep.status.toUpperCase()}{dep.latency_ms != null ? ` (${dep.latency_ms.toFixed(1)}ms)` : ''}
            </code>
          </div>
        ))}
        {health.dependencies.length === 0 && (
          <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>No dependency checks reported.</p>
        )}
      </div>
    </div>
  )
}
