"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, Clock, CheckCircle, Search, Play, ShieldAlert, Cpu, Activity, UserCheck } from "lucide-react";
import Link from "next/link";
import { Sidebar } from "@/components/layout/Sidebar";
import { API_BASE, api, authHeaders } from "@/lib/api";

export default function IncidentDetailPage({ params }: { params: { id: string } }) {
  const [incident, setIncident] = useState<any>(null);
  const [rootCauses, setRootCauses] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [resolutionNotes, setResolutionNotes] = useState("");
  const [actionProcessing, setActionProcessing] = useState(false);

  useEffect(() => {
    async function fetchData() {
      try {
        const [incRes, rcRes] = await Promise.all([
          fetch(`${API_BASE}/api/v1/incidents/${params.id}`, { headers: authHeaders() }),
          fetch(`${API_BASE}/api/v1/incidents/${params.id}/root-cause`, { headers: authHeaders() })
        ]);
        
        if (incRes.ok) setIncident(await incRes.json());
        if (rcRes.ok) setRootCauses(await rcRes.json());
      } catch (e) {
        console.error("Failed to fetch incident data", e);
      } finally {
        setLoading(false);
      }
    }
    fetchData();
  }, [params.id]);

  const handleAction = async (action: string) => {
    setActionProcessing(true);
    try {
      const updated = await api.incidents.action(
        params.id,
        action as 'APPROVE' | 'REJECT' | 'ESCALATE' | 'RESOLVE',
        resolutionNotes
      );
      setIncident(updated);
      setResolutionNotes("");
    } catch (e) {
      console.error(`Failed to execute action: ${action}`, e);
    } finally {
      setActionProcessing(false);
    }
  };

  if (loading) return <div className="p-8">Loading...</div>;
  if (!incident) return <div className="p-8 text-red-500">Incident not found</div>;

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content flex flex-col p-8 overflow-y-auto">
        <div className="flex justify-between items-start mb-6">
          <div>
            <div className="flex items-center gap-3 mb-2">
              <h1 className="text-2xl font-bold text-gray-900">Incident {incident.id.split('-')[0]}</h1>
              <span className="px-2 py-1 bg-red-100 text-red-800 text-xs font-bold rounded uppercase">{incident.severity}</span>
              <span className="px-2 py-1 bg-blue-100 text-blue-800 text-xs font-bold rounded uppercase">{incident.status}</span>
              {incident.human_approval_state && (
                <span className="px-2 py-1 bg-purple-100 text-purple-800 text-xs font-bold rounded uppercase flex items-center gap-1">
                  <UserCheck className="w-3 h-3" /> {incident.human_approval_state}
                </span>
              )}
            </div>
            <p className="text-gray-600 text-sm">{incident.title}</p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          <div className="col-span-2 space-y-6">
            
            {/* Root Cause Hypothesis (Phase 5) */}
            <div className="card" style={{ padding: '24px' }}>
              <h2 className="text-sm font-semibold text-primary uppercase tracking-wider mb-4 border-b border-gray-100 pb-2">
                Candidate Root Causes
              </h2>
              {rootCauses?.candidates?.length > 0 ? (
                <div className="space-y-6">
                  {rootCauses.candidates.map((candidate: any, idx: number) => (
                    <div key={idx} className="bg-gray-50 border border-gray-200 rounded p-4">
                      <div className="flex justify-between">
                        <span className="font-semibold text-gray-800">Model-generated hypothesis: {candidate.hypothesis}</span>
                        <span className="text-xs bg-gray-200 px-2 py-1 rounded">Score: {(candidate.score * 100).toFixed(0)}%</span>
                      </div>
                      <div className="mt-3">
                        <span className="text-xs text-gray-500 font-semibold uppercase tracking-wide">Evidence</span>
                        <ul className="list-disc pl-5 mt-1 space-y-1 text-sm text-gray-700">
                          {candidate.evidence?.map((ev: string, i: number) => (
                            <li key={i}>{ev}</li>
                          ))}
                        </ul>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-gray-500 text-sm italic">No candidate root causes identified.</p>
              )}
            </div>

            {/* Investigation Timeline & Audit Trail */}
            <div className="card" style={{ padding: '24px' }}>
              <h2 className="text-sm font-semibold text-primary uppercase tracking-wider mb-4 border-b border-gray-100 pb-2">
                Investigation Timeline (Audit Trail)
              </h2>
              <div className="space-y-4">
                {incident.audit_trail?.sort((a:any,b:any) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()).map((audit: any, i: number) => (
                  <div key={audit.id} className="flex gap-4">
                    <div className="flex flex-col items-center">
                      <div className="w-2 h-2 bg-gray-400 rounded-full mt-1.5"></div>
                      {i < incident.audit_trail.length - 1 && <div className="w-px h-full bg-gray-200 my-1"></div>}
                    </div>
                    <div className="pb-4">
                      <p className="text-xs text-gray-500 font-mono">
                        {new Date(audit.timestamp).toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' })}
                        {' — '}
                        {new Date(audit.timestamp).toLocaleDateString()}
                      </p>
                      <p className="text-sm text-gray-900 font-medium capitalize">{audit.action}</p>
                      {audit.details && (
                        <p className="text-xs text-gray-600 mt-1">{JSON.stringify(audit.details)}</p>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
            
            {/* Resolution Form */}
            {incident.status !== "RESOLVED" && incident.status !== "CLOSED" && (
              <div className="card" style={{ padding: '24px' }}>
                <h2 className="text-sm font-semibold text-primary uppercase tracking-wider mb-4 border-b border-gray-100 pb-2">
                  Human-in-the-Loop Actions
                </h2>
                <div className="space-y-4">
                  <textarea 
                    className="w-full border rounded p-2 text-sm" 
                    placeholder="Resolution notes or escalation reasoning..."
                    value={resolutionNotes}
                    onChange={e => setResolutionNotes(e.target.value)}
                    rows={3}
                  />
                  <div className="flex gap-3">
                    <button disabled={actionProcessing} onClick={() => handleAction('APPROVE')} className="bg-green-600 text-white px-4 py-2 rounded text-sm hover:bg-green-700">Approve Hypothesis</button>
                    <button disabled={actionProcessing} onClick={() => handleAction('REJECT')} className="bg-red-600 text-white px-4 py-2 rounded text-sm hover:bg-red-700">Reject</button>
                    <button disabled={actionProcessing} onClick={() => handleAction('ESCALATE')} className="bg-yellow-600 text-white px-4 py-2 rounded text-sm hover:bg-yellow-700">Escalate</button>
                    <button disabled={actionProcessing} onClick={() => handleAction('RESOLVE')} className="bg-blue-600 text-white px-4 py-2 rounded text-sm hover:bg-blue-700">Resolve</button>
                  </div>
                </div>
              </div>
            )}
            
            {incident.resolution && (
              <div className="card bg-green-50" style={{ padding: '24px' }}>
                 <h2 className="text-sm font-semibold text-green-800 uppercase tracking-wider mb-2">Resolution Notes</h2>
                 <p className="text-sm text-green-900">{incident.resolution}</p>
              </div>
            )}
          </div>

          <div className="space-y-6">
            <div className="card" style={{ padding: '24px' }}>
              <h2 className="text-sm font-semibold text-primary uppercase tracking-wider mb-4 border-b border-gray-100 pb-2">
                Incident Details
              </h2>
              <div className="space-y-3 text-sm">
                <div className="flex justify-between border-b pb-1">
                  <span className="text-gray-500">Device</span>
                  <span className="font-medium text-gray-900">{incident.entity_id}</span>
                </div>
                <div className="flex justify-between border-b pb-1">
                  <span className="text-gray-500">Triggering Metric</span>
                  <span className="font-medium text-gray-900">{incident.triggering_metric || "N/A"}</span>
                </div>
                <div className="flex justify-between border-b pb-1">
                  <span className="text-gray-500">Observed Value</span>
                  <span className="font-medium text-gray-900">{incident.observed_value ?? "N/A"}</span>
                </div>
                <div className="flex justify-between border-b pb-1">
                  <span className="text-gray-500">Baseline / Expected</span>
                  <span className="font-medium text-gray-900">{incident.expected_value ?? "N/A"}</span>
                </div>
                <div className="flex justify-between border-b pb-1">
                  <span className="text-gray-500">Detection Time</span>
                  <span className="font-medium text-gray-900">
                    {incident.detection_timestamp ? new Date(incident.detection_timestamp).toLocaleTimeString() : "N/A"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-gray-500">Model Version</span>
                  <span className="font-medium text-gray-900">{incident.model_version || "N/A"}</span>
                </div>
              </div>
            </div>
            
            {(incident.related_devices?.length > 0 || incident.related_incidents?.length > 0) && (
              <div className="card" style={{ padding: '24px' }}>
                <h2 className="text-sm font-semibold text-primary uppercase tracking-wider mb-4 border-b border-gray-100 pb-2">
                  Correlation & Topology
                </h2>
                {incident.related_devices?.length > 0 && (
                  <div className="mb-4">
                    <span className="text-xs text-gray-500 uppercase">Related Devices</span>
                    <div className="flex flex-wrap gap-2 mt-1">
                      {incident.related_devices.map((d: string) => <span key={d} className="badge badge-neutral text-xs">{d}</span>)}
                    </div>
                  </div>
                )}
                {incident.related_incidents?.length > 0 && (
                  <div>
                    <span className="text-xs text-gray-500 uppercase">Related Incidents</span>
                    <div className="flex flex-wrap gap-2 mt-1">
                      {incident.related_incidents.map((inc: string) => <span key={inc} className="badge badge-neutral text-xs">{inc}</span>)}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
