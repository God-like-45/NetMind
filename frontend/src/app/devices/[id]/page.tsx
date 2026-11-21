'use client';

import React, { useEffect, useState } from "react";
import { ArrowLeft, Server, Activity, ShieldAlert, FileText, Settings, HeartPulse, HardDrive, Wifi, Clock, AlertTriangle } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";

type Interface = {
  id: string;
  name: string;
  capacity_mbps: number;
  status: string;
};

type Incident = {
  id: string;
  title: string;
  status: string;
  severity: string;
  created_at: string;
};

type ConfigChange = {
  timestamp: string;
  action: string;
  user: string;
  status: string;
};

type DeviceDetail = {
  identity: {
    id: string;
    hostname: string;
    type: string;
    ip_address: string;
    location: string;
    status: string;
  };
  metrics: {
    cpu_utilization: number;
    memory_utilization: number;
    packet_loss: number;
    latency: number;
    uptime: string;
    timestamp: string;
  };
  interfaces: Interface[];
  incidents: Incident[];
  recent_config_changes: ConfigChange[];
};

export default function DeviceDetailPage() {
  const params = useParams();
  const id = params?.id as string;
  
  const [device, setDevice] = useState<DeviceDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    
    async function fetchDevice() {
      try {
        const response = await fetch(`${process.env.NEXT_PUBLIC_API_BASE_URL || 'http://localhost:8001'}/api/v1/network/devices/${id}`);
        if (!response.ok) {
          if (response.status === 404) {
            throw new Error('Device not found');
          }
          throw new Error('Failed to fetch device details');
        }
        const data = await response.json();
        setDevice(data);
        setError(null);
      } catch (e: any) {
        console.error('Error fetching device:', e);
        setError(e.message || 'Failed to connect to backend API');
      } finally {
        setLoading(false);
      }
    }
    
    fetchDevice();
  }, [id]);

  if (loading) {
    return (
      <div className="p-8 h-full flex flex-col items-center justify-center">
        <div className="text-gray-500">Loading device information...</div>
      </div>
    );
  }

  if (error || !device) {
    return (
      <div className="p-8 h-full flex flex-col">
        <div className="mb-6">
          <Link href="/devices" className="text-blue-600 hover:text-blue-800 flex items-center gap-1 text-sm font-medium w-fit mb-4">
            <ArrowLeft className="w-4 h-4" /> Back to Devices
          </Link>
          <h1 className="text-2xl font-bold text-gray-900">Device Error</h1>
        </div>
        <div className="bg-white border border-red-200 rounded-md p-8 flex flex-col items-center justify-center text-red-600">
          <AlertTriangle className="w-12 h-12 mb-4 text-red-500" />
          <p className="font-semibold text-lg">{error || 'Device not found'}</p>
          <p className="text-sm text-red-400 mt-2">The requested device ID ({id}) could not be loaded.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="p-8 h-full flex flex-col overflow-y-auto">
      <div className="mb-6 flex justify-between items-start">
        <div>
          <Link href="/devices" className="text-blue-600 hover:text-blue-800 flex items-center gap-1 text-sm font-medium w-fit mb-4">
            <ArrowLeft className="w-4 h-4" /> Back to Devices
          </Link>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
              <Server className="w-6 h-6 text-gray-700" />
              {device.identity.hostname}
            </h1>
            <span className={`px-2 py-1 text-xs font-bold rounded-sm uppercase ${
              device.identity.status === 'active' ? 'bg-green-100 text-green-800' : 
              device.identity.status === 'warning' ? 'bg-yellow-100 text-yellow-800' : 
              'bg-red-100 text-red-800'
            }`}>
              {device.identity.status}
            </span>
          </div>
          <p className="text-sm text-gray-500 mt-1">{device.identity.location} • {device.identity.ip_address}</p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-6">
        {/* Device Identity */}
        <div className="bg-white border border-gray-200 rounded-md p-6 shadow-sm">
          <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wider mb-4 flex items-center gap-2">
            <FileText className="w-4 h-4" /> Identity
          </h2>
          <div className="space-y-3 text-sm">
            <div className="flex justify-between">
              <span className="text-gray-500">Hostname</span>
              <span className="font-medium text-gray-900">{device.identity.hostname}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-500">Type</span>
              <span className="font-medium text-gray-900 capitalize">{device.identity.type}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-500">IP Address</span>
              <span className="font-mono text-gray-900">{device.identity.ip_address}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-gray-500">Location</span>
              <span className="font-medium text-gray-900">{device.identity.location}</span>
            </div>
          </div>
        </div>

        {/* Operational Metrics */}
        <div className="bg-white border border-gray-200 rounded-md p-6 shadow-sm md:col-span-2">
          <div className="flex justify-between items-center mb-4">
            <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wider flex items-center gap-2">
              <Activity className="w-4 h-4" /> Operational Metrics
            </h2>
            <span className="text-xs text-gray-400 flex items-center gap-1">
              <Clock className="w-3 h-3" /> Updated {new Date(device.metrics.timestamp).toLocaleTimeString()}
            </span>
          </div>
          
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="bg-gray-50 p-4 rounded border border-gray-100">
              <div className="text-gray-500 text-xs uppercase mb-1 flex items-center gap-1"><HeartPulse className="w-3 h-3"/> CPU Util</div>
              <div className={`text-xl font-bold ${device.metrics.cpu_utilization > 80 ? 'text-red-600' : 'text-gray-900'}`}>
                {device.metrics.cpu_utilization}%
              </div>
            </div>
            <div className="bg-gray-50 p-4 rounded border border-gray-100">
              <div className="text-gray-500 text-xs uppercase mb-1 flex items-center gap-1"><HardDrive className="w-3 h-3"/> Mem Util</div>
              <div className={`text-xl font-bold ${device.metrics.memory_utilization > 80 ? 'text-red-600' : 'text-gray-900'}`}>
                {device.metrics.memory_utilization}%
              </div>
            </div>
            <div className="bg-gray-50 p-4 rounded border border-gray-100">
              <div className="text-gray-500 text-xs uppercase mb-1 flex items-center gap-1"><Wifi className="w-3 h-3"/> Pkt Loss</div>
              <div className={`text-xl font-bold ${device.metrics.packet_loss > 1 ? 'text-red-600' : 'text-gray-900'}`}>
                {device.metrics.packet_loss}%
              </div>
            </div>
            <div className="bg-gray-50 p-4 rounded border border-gray-100">
              <div className="text-gray-500 text-xs uppercase mb-1 flex items-center gap-1"><Activity className="w-3 h-3"/> Latency</div>
              <div className={`text-xl font-bold ${device.metrics.latency > 100 ? 'text-red-600' : 'text-gray-900'}`}>
                {device.metrics.latency}ms
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Interfaces / Topology Nodes */}
        <div className="bg-white border border-gray-200 rounded-md shadow-sm overflow-hidden flex flex-col">
          <div className="p-4 border-b border-gray-200 bg-gray-50">
            <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wider">Related Topology Interfaces</h2>
          </div>
          <div className="p-0 overflow-auto max-h-64">
            {device.interfaces.length === 0 ? (
              <div className="p-4 text-sm text-gray-500 text-center">No interfaces found</div>
            ) : (
              <table className="w-full text-left text-sm">
                <thead className="bg-white sticky top-0">
                  <tr className="text-gray-500 text-xs uppercase">
                    <th className="p-3 font-medium border-b">Name</th>
                    <th className="p-3 font-medium border-b">Capacity</th>
                    <th className="p-3 font-medium border-b">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {device.interfaces.map(iface => (
                    <tr key={iface.id} className="border-b border-gray-50 last:border-0 hover:bg-gray-50">
                      <td className="p-3 font-medium text-gray-900">{iface.name}</td>
                      <td className="p-3 text-gray-600">{iface.capacity_mbps} Mbps</td>
                      <td className="p-3">
                        <span className={`inline-flex w-2 h-2 rounded-full ${iface.status === 'up' ? 'bg-green-500' : 'bg-red-500'}`} title={iface.status}></span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>

        <div className="flex flex-col gap-6">
          {/* Incidents */}
          <div className="bg-white border border-gray-200 rounded-md shadow-sm overflow-hidden">
            <div className="p-4 border-b border-gray-200 bg-gray-50 flex items-center gap-2">
              <ShieldAlert className="w-4 h-4 text-red-600" />
              <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wider">Recent Incidents</h2>
            </div>
            <div className="p-0 max-h-48 overflow-auto">
              {device.incidents.length === 0 ? (
                <div className="p-4 text-sm text-gray-500 text-center">No recent incidents affecting this device.</div>
              ) : (
                <ul className="divide-y divide-gray-100">
                  {device.incidents.map(inc => (
                    <li key={inc.id} className="p-4 flex flex-col gap-1 hover:bg-gray-50">
                      <div className="flex justify-between items-start">
                        <span className="font-medium text-gray-900 text-sm">{inc.title}</span>
                        <span className={`px-2 py-0.5 text-[10px] font-bold rounded-sm uppercase ${
                          inc.severity === 'CRITICAL' ? 'bg-red-100 text-red-800' : 
                          inc.severity === 'HIGH' ? 'bg-orange-100 text-orange-800' : 
                          'bg-yellow-100 text-yellow-800'
                        }`}>
                          {inc.severity}
                        </span>
                      </div>
                      <div className="flex justify-between items-center text-xs text-gray-500">
                        <span>{new Date(inc.created_at).toLocaleString()}</span>
                        <span>{inc.status}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          {/* Config Changes */}
          <div className="bg-white border border-gray-200 rounded-md shadow-sm overflow-hidden">
            <div className="p-4 border-b border-gray-200 bg-gray-50 flex items-center gap-2">
              <Settings className="w-4 h-4 text-gray-600" />
              <h2 className="text-sm font-semibold text-gray-700 uppercase tracking-wider">Recent Config Changes</h2>
            </div>
            <div className="p-0">
              {device.recent_config_changes.length === 0 ? (
                <div className="p-4 text-sm text-gray-500 text-center">No recent configuration changes.</div>
              ) : (
                <ul className="divide-y divide-gray-100">
                  {device.recent_config_changes.map((conf, idx) => (
                    <li key={idx} className="p-4 flex flex-col gap-1 text-sm">
                      <div className="flex justify-between">
                        <span className="font-medium text-gray-800">{conf.action}</span>
                        <span className="text-green-600 font-medium text-xs">{conf.status}</span>
                      </div>
                      <div className="flex justify-between text-xs text-gray-500">
                        <span>By: {conf.user}</span>
                        <span>{new Date(conf.timestamp).toLocaleString()}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
