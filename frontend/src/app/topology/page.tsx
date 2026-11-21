import TopologyGraph from "@/components/TopologyGraph";

export default function TopologyPage() {
  return (
    <div className="flex flex-col h-[calc(100vh-4rem)] p-6 gap-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-gray-900">Network Topology</h1>
          <p className="text-sm text-gray-500 mt-1">Dependency graph map of devices, links, and services.</p>
        </div>
        <div className="flex gap-2">
          <div className="flex items-center gap-2 text-xs text-gray-600">
            <span className="w-3 h-3 rounded-full bg-blue-500"></span> Region
          </div>
          <div className="flex items-center gap-2 text-xs text-gray-600">
            <span className="w-3 h-3 rounded-full bg-emerald-500"></span> Device
          </div>
          <div className="flex items-center gap-2 text-xs text-gray-600">
            <span className="w-3 h-3 rounded-full bg-purple-500"></span> Interface
          </div>
          <div className="flex items-center gap-2 text-xs text-gray-600">
            <span className="w-3 h-3 rounded-full bg-amber-500"></span> Service
          </div>
        </div>
      </div>
      
      <div className="flex-1 min-h-0 bg-white rounded-xl shadow-sm border border-gray-200">
        <TopologyGraph />
      </div>
    </div>
  );
}
