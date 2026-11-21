'use client';

import React, { useEffect, useState } from "react";
import { Server, ArrowRight, Search, AlertTriangle } from "lucide-react";
import Link from "next/link";
import { Sidebar } from "@/components/layout/Sidebar";
import { apiFetch } from "@/lib/api";

type Device = {
  id: string;
  type: string;
  status: string;
  ip_address: string;
  location: string;
  hostname: string;
};

export default function DevicesPage() {
  const [devices, setDevices] = useState<Device[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState("");

  useEffect(() => {
    async function fetchDevices() {
      try {
        const data = await apiFetch<Device[]>('/api/v1/network/devices');
        setDevices(data);
        setError(null);
      } catch (e: any) {
        console.error('Error fetching devices:', e);
        setError(e.message || 'Failed to connect to backend API');
      } finally {
        setLoading(false);
      }
    }
    
    fetchDevices();
  }, []);

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <div className="flex justify-between items-center">
              <div>
                <h1 className="page-title">Network Devices</h1>
                <p className="page-subtitle">Monitor and manage physical and virtual infrastructure</p>
              </div>
              <div className="relative">
          <Search className="w-4 h-4 absolute left-3 top-3 text-gray-400" />
          <input 
            type="text" 
            placeholder="Search devices..." 
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="pl-9 pr-4 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>
      </div>
      </div>

      <div className="bg-white border border-gray-200 rounded-md overflow-hidden">
        {loading ? (
          <div className="p-8 text-center text-gray-500">Loading devices from backend...</div>
        ) : error ? (
          <div className="p-8 flex flex-col items-center justify-center text-red-600">
            <AlertTriangle className="w-8 h-8 mb-2 text-red-500" />
            <p className="font-semibold">Backend Unavailable</p>
            <p className="text-sm text-red-400">{error}</p>
          </div>
        ) : devices.length === 0 ? (
          <div className="p-8 text-center text-gray-500">No devices found. Run the simulator to seed the environment.</div>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Hostname</th>
                <th>Type</th>
                <th>IP Address</th>
                <th>Location</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {devices
                .filter(d => d.hostname.toLowerCase().includes(searchTerm.toLowerCase()) || d.ip_address.includes(searchTerm))
                .map((device) => (
                <tr key={device.id}>
                  <td className="font-medium text-primary flex items-center gap-2">
                    <Server className="w-4 h-4 text-muted" />
                    {device.hostname}
                  </td>
                  <td className="text-secondary capitalize">{device.type}</td>
                  <td className="text-secondary font-mono">{device.ip_address}</td>
                  <td className="text-secondary">{device.location}</td>
                  <td>
                    <span className={`badge ${
                      device.status === 'active' ? 'badge-ok' :
                      device.status === 'warning' ? 'badge-degraded' :
                      'badge-critical'
                    }`}>
                      {device.status.toUpperCase()}
                    </span>
                  </td>
                  <td>
                    <Link href={`/devices/${device.id}`} className="text-info hover:text-interactive-hover font-medium text-sm flex items-center gap-1">
                      Details <ArrowRight className="w-3 h-3" />
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        </div>
      </div>
    </main>
  </div>
  );
}
