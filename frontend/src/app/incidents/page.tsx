'use client';

import { Sidebar } from '@/components/layout/Sidebar'
import { useState, useEffect } from 'react'
import Link from 'next/link'
import { api, apiFetch } from '@/lib/api'

interface Incident {
  id: string;
  title: string;
  description: string;
  status: string;
  severity: string;
  created_at: string;
  model_version: string;
}

export default function IncidentsPage() {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function fetchIncidents() {
      try {
        const data = await apiFetch<Incident[]>('/api/v1/incidents');
        setIncidents(data);
      } catch (e) {
        console.error('Failed to fetch incidents', e);
      } finally {
        setLoading(false);
      }
    }
    fetchIncidents();
    const interval = setInterval(fetchIncidents, 5000);
    return () => clearInterval(interval);
  }, []);

  const getStatusBadge = (status: string) => {
    switch(status) {
      case 'DETECTED': return <span className="badge badge-warning">Detected</span>;
      case 'INVESTIGATING': return <span className="badge badge-info">Investigating</span>;
      case 'CONFIRMED': return <span className="badge badge-error">Confirmed</span>;
      case 'MITIGATED': return <span className="badge badge-success">Mitigated</span>;
      case 'RESOLVED': return <span className="badge badge-success">Resolved</span>;
      case 'CLOSED': return <span className="badge">Closed</span>;
      default: return <span className="badge">{status}</span>;
    }
  };

  const getSeverityBadge = (severity: string) => {
    switch(severity) {
      case 'CRITICAL': return <span className="badge badge-error">Critical</span>;
      case 'HIGH': return <span className="badge badge-warning">High</span>;
      case 'MEDIUM': return <span className="badge badge-info">Medium</span>;
      case 'LOW': return <span className="badge">Low</span>;
      default: return <span className="badge">{severity}</span>;
    }
  };

  const handleApprove = async (id: string) => {
    try {
      // Use the approval action endpoint, not a raw PATCH of `status`: approving has to
      // record the acting user in the audit trail and set human_approval_state.
      await api.incidents.action(id, 'APPROVE');
      setIncidents(incidents.map(inc =>
        inc.id === id ? { ...inc, status: 'CONFIRMED', human_approval_state: 'APPROVED' } : inc
      ));
    } catch (e: any) {
      if (e?.error_code === 'HTTP_401') {
        alert("Unauthorized. Please sign in first.");
        window.location.href = '/login';
      } else if (e?.error_code === 'HTTP_403') {
        alert("Forbidden. You need OPERATOR or ADMIN privileges to approve incidents.");
      } else {
        alert(e?.message || "Failed to approve incident.");
      }
    }
  };

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <h1 className="page-title">Incidents</h1>
            <p className="page-subtitle">
              Active and historical network incidents detected by NetMind AI
            </p>
          </div>

          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <div className="card-header" style={{ padding: '16px 20px' }}>
              <span className="card-title">Incident Queue</span>
            </div>
            <table className="data-table" aria-label="Incidents table">
              <thead>
                <tr>
                  <th scope="col">Title</th>
                  <th scope="col">Status</th>
                  <th scope="col">Severity</th>
                  <th scope="col">Detected At</th>
                  <th scope="col">Model</th>
                  <th scope="col" style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading && incidents.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: 'center', padding: '48px', color: 'var(--color-text-muted)', fontSize: 'var(--text-sm)' }}>
                      Loading incidents...
                    </td>
                  </tr>
                ) : incidents.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: 'center', padding: '48px', color: 'var(--color-text-muted)', fontSize: 'var(--text-sm)' }}>
                      No incidents detected. The network is healthy.
                    </td>
                  </tr>
                ) : (
                  incidents.map((incident) => (
                    <tr key={incident.id}>
                      <td style={{ fontWeight: 500, paddingBottom: incident.description ? '8px' : undefined }}>
                        <Link href={`/incidents/${incident.id}`} style={{ color: 'var(--color-text-primary)', fontWeight: 600 }}>
                          {incident.title}
                        </Link>
                        {incident.description && (
                          <div style={{ marginTop: '8px', fontSize: '0.85em', color: 'var(--color-text-secondary)', whiteSpace: 'pre-wrap', lineHeight: '1.4' }}>
                            {incident.description}
                          </div>
                        )}
                      </td>
                      <td>{getStatusBadge(incident.status)}</td>
                      <td>{getSeverityBadge(incident.severity)}</td>
                      <td>{new Date(incident.created_at).toLocaleString()}</td>
                      <td><span style={{fontFamily: "monospace", fontSize: "11px", color: "var(--color-text-secondary)"}}>{incident.model_version || 'N/A'}</span></td>
                      <td style={{ textAlign: 'right' }}>
                        {incident.status === 'CONFIRMED' && (
                          <button 
                            className="btn btn-primary btn-sm" 
                            onClick={() => handleApprove(incident.id)}
                            title="Approve AI Recommendation and Mitigate"
                          >
                            Approve
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </main>
    </div>
  )
}
