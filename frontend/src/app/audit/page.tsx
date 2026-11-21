import React from "react";
import { Shield, Search } from "lucide-react";

export default function AuditLogsPage() {
  const logs = [
    { time: "2026-09-30 14:22:11", user: "admin@netmind.local", action: "CONFIG_CHANGE", resource: "core-rtr-01", status: "SUCCESS" },
    { time: "2026-09-30 13:15:00", user: "john.doe@netmind.local", action: "INVESTIGATION_START", resource: "INC-9912", status: "SUCCESS" },
    { time: "2026-09-30 10:05:42", user: "system_agent", action: "TOOL_EXECUTION", resource: "get_topology()", status: "SUCCESS" },
    { time: "2026-09-30 09:12:11", user: "unknown", action: "LOGIN", resource: "API", status: "FAILED" },
  ];

  return (
    <div className="p-8 h-full flex flex-col overflow-y-auto">
      <div className="mb-6 flex justify-between items-center">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Audit Logs</h1>
          <p className="text-sm text-gray-500">Immutable record of system and user actions</p>
        </div>
        <div className="relative">
          <Search className="w-4 h-4 absolute left-3 top-3 text-gray-400" />
          <input 
            type="text" 
            placeholder="Search logs..." 
            className="pl-9 pr-4 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>
      </div>

      <div className="bg-white border border-gray-200 rounded-md overflow-hidden">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="bg-gray-50 border-b border-gray-200 text-xs font-semibold text-gray-600 uppercase tracking-wider">
              <th className="p-4">Timestamp</th>
              <th className="p-4">User</th>
              <th className="p-4">Action</th>
              <th className="p-4">Resource</th>
              <th className="p-4">Status</th>
            </tr>
          </thead>
          <tbody className="text-sm">
            {logs.map((log, i) => (
              <tr key={i} className="border-b border-gray-100 hover:bg-gray-50">
                <td className="p-4 text-gray-500 font-mono text-xs">{log.time}</td>
                <td className="p-4 text-gray-900 font-medium">{log.user}</td>
                <td className="p-4 text-gray-600 font-mono text-xs">{log.action}</td>
                <td className="p-4 text-gray-600">{log.resource}</td>
                <td className="p-4">
                  <span className={`px-2 py-1 text-xs font-medium rounded-sm ${log.status === 'SUCCESS' ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'}`}>
                    {log.status}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
