"use client";

import { useEffect, useState } from "react";
import { API_BASE, authHeaders } from "@/lib/api";

type DeviceMeta = {
  hostname: string;
  type: string;
  ip_address: string;
  location: string;
  status: string;
};

type IncidentMeta = {
  entity_id: string;
  entity_type: string;
  severity: string;
  status: string;
  title: string;
  description: string;
};

/**
 * Loads the incident and its device details for the investigation page.
 * Split from the page (a server component) because hooks need a client component.
 */
export function IncidentDetails({ incidentId }: { incidentId: string }) {
  const [incident, setIncident] = useState<IncidentMeta | null>(null);
  const [deviceMeta, setDeviceMeta] = useState<DeviceMeta | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function fetchIncident() {
      try {
        const incRes = await fetch(`${API_BASE}/api/v1/incidents/${incidentId}`, {
          headers: authHeaders(),
        });
        if (!incRes.ok) throw new Error(`Incident ${incidentId} not found (HTTP ${incRes.status})`);
        const inc = await incRes.json();
        setIncident(inc);

        try {
          const devRes = await fetch(
            `${API_BASE}/api/v1/network/devices/${inc.entity_id}`,
            { headers: authHeaders() }
          );
          if (devRes.ok) {
            const dev = await devRes.json();
            setDeviceMeta({
              hostname: dev.identity?.hostname || dev.hostname || inc.entity_id,
              type: dev.identity?.type || dev.type || "Unknown",
              ip_address: dev.identity?.ip_address || dev.ip_address || "N/A",
              location: dev.identity?.location || dev.location || "N/A",
              status: dev.identity?.status || dev.status || "N/A",
            });
          }
        } catch {
          // Non-fatal; continue with what we have.
        }

        if (!cancelled) setLoading(false);
      } catch (e: any) {
        if (!cancelled) {
          setError(e.message || "Failed to load incident details");
          setLoading(false);
        }
      }
    }
    fetchIncident();
    return () => { cancelled = true; };
  }, [incidentId]);

  return (
    <div className="flex flex-col gap-4 overflow-y-auto pr-2">
      <div className="card">
        <div className="card-header">
          <span className="card-title">Incident Details</span>
        </div>
        <div className="grid grid-cols-2 gap-y-3 text-sm">
          <div className="text-gray-500">ID</div>
          <div className="font-mono text-gray-800">{incidentId}</div>
          <div className="text-gray-500">Entity</div>
          <div className="font-mono text-gray-800">
            {deviceMeta?.hostname || incident?.entity_id || (loading ? "Loading..." : "N/A")}
          </div>
          <div className="text-gray-500">Type</div>
          <div className="font-mono text-gray-800">{deviceMeta?.type || "N/A"}</div>
          <div className="text-gray-500">IP Address</div>
          <div className="font-mono text-gray-800">{deviceMeta?.ip_address || "N/A"}</div>
          <div className="text-gray-500">Location</div>
          <div className="font-mono text-gray-800">{deviceMeta?.location || "N/A"}</div>
          <div className="text-gray-500">Severity</div>
          <div>
            <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${
              incident?.severity === "CRITICAL" ? "bg-red-100 text-red-800" :
              incident?.severity === "HIGH" ? "bg-amber-100 text-amber-800" :
              "bg-gray-100 text-gray-800"
            }`}>
              {incident?.severity || (loading ? "..." : "N/A")}
            </span>
          </div>
          <div className="text-gray-500">Status</div>
          <div className="font-semibold text-amber-600">{incident?.status || (loading ? "..." : "N/A")}</div>
          {incident?.title && (
            <>
              <div className="text-gray-500">Title</div>
              <div className="text-gray-800 font-medium">{incident.title}</div>
            </>
          )}
        </div>
      </div>

      <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-5">
        <h3 className="font-medium text-gray-900 mb-2">Telemetry Snapshot</h3>
        {loading ? (
          <div className="h-40 bg-gray-50 rounded border border-gray-100 flex items-center justify-center text-sm text-gray-400 animate-pulse">
            Loading telemetry data...
          </div>
        ) : error ? (
          <div className="h-40 bg-gray-50 rounded border border-gray-100 flex items-center justify-center text-sm text-red-500 px-4 text-center">
            {error}
          </div>
        ) : (
          <div className="h-40 bg-gray-50 rounded border border-gray-100 flex items-center justify-center text-sm text-gray-400">
            Metric chart visualization placeholder
          </div>
        )}
      </div>
    </div>
  );
}
