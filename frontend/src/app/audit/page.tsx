"use client";

import { useEffect, useMemo, useState } from "react";
import { Shield, Search } from "lucide-react";
import { apiFetch } from "@/lib/api";

type AuditRecord = {
  id: string;
  incident_id: string;
  action: string;
  timestamp: string;
  user_id: string | null;
  details: Record<string, unknown> | null;
};

export default function AuditLogsPage() {
  const [records, setRecords] = useState<AuditRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        // Audit rows live on each incident; flatten them into one chronological log.
        const incidents = await apiFetch<{ id: string; audit_trail?: Omit<AuditRecord, "incident_id">[] | null }[]>(
          "/api/v1/incidents?limit=200"
        );
        const flat: AuditRecord[] = incidents.flatMap((inc) =>
          (inc.audit_trail ?? []).map((row) => ({ ...row, incident_id: inc.id }))
        );
        flat.sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());
        if (!cancelled) setRecords(flat);
      } catch (e) {
        if (!cancelled) setError((e as Error).message || "Failed to load audit records");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, []);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return records;
    return records.filter(
      (r) =>
        r.action.toLowerCase().includes(q) ||
        r.incident_id.toLowerCase().includes(q) ||
        (r.user_id ?? "").toLowerCase().includes(q) ||
        JSON.stringify(r.details ?? {}).toLowerCase().includes(q)
    );
  }, [records, search]);

  return (
    <div className="p-8 h-full flex flex-col overflow-y-auto">
      <div className="mb-6 flex justify-between items-center">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Shield className="w-5 h-5" /> Audit Logs
          </h1>
          <p className="text-sm text-gray-500">Immutable record of incident actions across the system</p>
        </div>
        <div className="relative">
          <Search className="w-4 h-4 absolute left-3 top-3 text-gray-400" />
          <input
            type="text"
            placeholder="Search action, incident, user..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-9 pr-4 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>
      </div>

      <div className="bg-white border border-gray-200 rounded-md overflow-hidden">
        {loading ? (
          <div className="p-8 text-center text-sm text-gray-500">Loading audit records...</div>
        ) : error ? (
          <div className="p-8 text-center text-sm text-red-600">{error}</div>
        ) : filtered.length === 0 ? (
          <div className="p-8 text-center text-sm text-gray-500">
            No audit records yet. Run the telemetry pipeline to generate incidents and their audit trails.
          </div>
        ) : (
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-gray-50 border-b border-gray-200 text-xs font-semibold text-gray-600 uppercase tracking-wider">
                <th className="p-4">Timestamp</th>
                <th className="p-4">Incident</th>
                <th className="p-4">User</th>
                <th className="p-4">Action</th>
                <th className="p-4">Details</th>
              </tr>
            </thead>
            <tbody className="text-sm">
              {filtered.map((log) => (
                <tr key={log.id} className="border-b border-gray-100 hover:bg-gray-50">
                  <td className="p-4 text-gray-500 font-mono text-xs">
                    {new Date(log.timestamp).toLocaleString()}
                  </td>
                  <td className="p-4 text-gray-900 font-mono text-xs">{log.incident_id}</td>
                  <td className="p-4 text-gray-900 font-medium">{log.user_id ?? "system"}</td>
                  <td className="p-4 text-gray-600 font-mono text-xs uppercase">{log.action}</td>
                  <td className="p-4 text-gray-600 text-xs">
                    {log.details ? JSON.stringify(log.details) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
