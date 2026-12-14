import { IncidentDetails } from "@/components/IncidentDetails";
import InvestigationAssistant from "@/components/InvestigationAssistant";
import { Sidebar } from "@/components/layout/Sidebar";

export default async function InvestigationPage({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>
}) {
  const resolvedParams = await searchParams;
  const idParam = resolvedParams?.id;
  const incidentId = Array.isArray(idParam) ? idParam[0] ?? "INC-UNKNOWN" : idParam ?? "INC-UNKNOWN";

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
            <div className="w-1/2 h-full">
              <IncidentDetails incidentId={incidentId} />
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
