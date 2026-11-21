import InvestigationAssistant from "@/components/InvestigationAssistant";
import { Sidebar } from "@/components/layout/Sidebar";

export default async function InvestigationPage({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>
}) {
  const resolvedParams = await searchParams;
  const idParam = resolvedParams?.id;
  const incidentId = typeof idParam === 'string' ? idParam : "INC-UNKNOWN";

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <h1 className="page-title">Incident Investigation</h1>
            <p className="page-subtitle">Deep-dive analysis of {incidentId} using NetMind AI.</p>
          </div>
      
          <div className="flex flex-1 min-h-0 gap-6">
            <div className="w-1/2 flex flex-col gap-4 overflow-y-auto pr-2">
              <div className="card">
                <div className="card-header">
                  <span className="card-title">Incident Details</span>
                </div>
            <div className="grid grid-cols-2 gap-y-3 text-sm">
              <div className="text-gray-500">ID</div>
              <div className="font-mono text-gray-800">{incidentId}</div>
              <div className="text-gray-500">Entity</div>
              <div className="font-mono text-gray-800">router-b-id</div>
              <div className="text-gray-500">Severity</div>
              <div><span className="bg-red-100 text-red-800 px-2 py-0.5 rounded-full text-xs font-semibold">HIGH</span></div>
              <div className="text-gray-500">Status</div>
              <div className="font-semibold text-amber-600">INVESTIGATING</div>
              <div className="text-gray-500">Predicted Root Cause</div>
              <div className="text-gray-800 font-medium">Recent configuration change (BGP Policy)</div>
            </div>
          </div>
          
          <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-5">
            <h3 className="font-medium text-gray-900 mb-2">Telemetry Snapshot</h3>
            <div className="h-40 bg-gray-50 rounded border border-gray-100 flex items-center justify-center text-sm text-gray-400">
              Metric chart visualization placeholder
            </div>
          </div>
            </div>
            
            <div className="w-1/2 h-full">
              <InvestigationAssistant incidentId={incidentId} />
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
