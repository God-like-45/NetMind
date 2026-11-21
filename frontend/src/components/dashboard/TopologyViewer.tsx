'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/api';

type Interface = {
  id: string;
  name: string;
  capacity_mbps: number;
  status: string;
};

type Device = {
  id: string;
  name: string;
  type: string;
  ip_address: string;
  status: string;
  region: string;
  interfaces: Interface[];
};

export function TopologyViewer() {
  const [devices, setDevices] = useState<Device[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function fetchTopology() {
      try {
        const data = await apiFetch<{ devices: Device[] }>('/api/v1/network/topology');
        setDevices(data.devices || []);
      } catch (error) {
        console.error('Error fetching topology:', error);
      } finally {
        setLoading(false);
      }
    }

    fetchTopology();
  }, []);

  if (loading) {
    return <div style={{ padding: '20px', color: 'var(--color-text-muted)' }}>Loading network topology...</div>;
  }

  if (devices.length === 0) {
    return (
      <div style={{ padding: '20px', color: 'var(--color-text-muted)' }}>
        No topology data found. Run the simulator to seed the environment.
      </div>
    );
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
        <h3 className="card-title" style={{ margin: 0 }}>Network Topology</h3>
        <span className="badge badge-warning">Simulation Environment</span>
      </div>
      
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        {devices.map((device) => (
          <div key={device.id} style={{
            background: 'var(--color-bg-elevated)',
            border: '1px solid var(--color-border)',
            borderRadius: 'var(--radius-md)',
            padding: '16px'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '12px' }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <div className={`status-dot ${device.status === 'active' ? 'ok' : 'error'}`} />
                  <strong style={{ color: 'var(--color-text-primary)' }}>{device.name}</strong>
                  <span className="badge badge-neutral">{device.type}</span>
                </div>
                <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', marginTop: '4px' }}>
                  {device.ip_address} • {device.region}
                </div>
              </div>
            </div>
            
            {device.interfaces.length > 0 && (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: '8px' }}>
                {device.interfaces.map(iface => (
                  <div key={iface.id} style={{
                    background: 'var(--color-bg-subtle)',
                    padding: '8px',
                    borderRadius: 'var(--radius-sm)',
                    border: '1px solid var(--color-border)'
                  }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontSize: 'var(--text-sm)', color: 'var(--color-text-secondary)' }}>{iface.name}</span>
                      <div className={`status-dot ${iface.status === 'up' ? 'ok' : 'error'}`} />
                    </div>
                    <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)', fontFamily: 'var(--font-mono)', marginTop: '4px' }}>
                      {iface.capacity_mbps} Mbps
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
