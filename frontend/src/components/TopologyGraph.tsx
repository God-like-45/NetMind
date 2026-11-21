"use client";

import { useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { apiFetch } from "@/lib/api";

const ForceGraph2D = dynamic(() => import("react-force-graph-2d"), {
  ssr: false,
});

interface GraphData {
  nodes: any[];
  links: any[];
}

export default function TopologyGraph() {
  const [graphData, setGraphData] = useState<GraphData>({ nodes: [], links: [] });
  const [loading, setLoading] = useState(true);
  const containerRef = useRef<HTMLDivElement>(null);
  const [dimensions, setDimensions] = useState({ width: 800, height: 600 });

  useEffect(() => {
    if (containerRef.current) {
      setDimensions({
        width: containerRef.current.clientWidth,
        height: containerRef.current.clientHeight,
      });
    }

    const handleResize = () => {
      if (containerRef.current) {
        setDimensions({
          width: containerRef.current.clientWidth,
          height: containerRef.current.clientHeight,
        });
      }
    };

    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  useEffect(() => {
    async function fetchTopology() {
      try {
        // Topology reads now require a token; apiFetch attaches it and handles 401.
        const data = await apiFetch<GraphData>('/api/v1/topology');
        setGraphData(data);
      } catch (err) {
        console.error("Failed to fetch topology", err);
      } finally {
        setLoading(false);
      }
    }
    fetchTopology();
  }, []);

  const getNodeColor = (node: any) => {
    switch (node.type) {
      case "region": return "#3b82f6"; // blue
      case "device": return "#10b981"; // green
      case "interface": return "#8b5cf6"; // purple
      case "service": return "#f59e0b"; // amber
      default: return "#6b7280"; // gray
    }
  };

  const getEdgeColor = (link: any) => {
    switch (link.type) {
      case "hosts": return "rgba(107, 114, 128, 0.4)"; // gray
      case "connected_to": return "rgba(59, 130, 246, 0.8)"; // blue
      case "depends_on": return "rgba(245, 158, 11, 0.6)"; // amber
      default: return "rgba(107, 114, 128, 0.2)"; // gray
    }
  };

  if (loading) return <div className="text-sm text-gray-500">Loading topology map...</div>;

  return (
    <div ref={containerRef} className="w-full h-full min-h-[600px] border border-gray-200 rounded-lg overflow-hidden bg-gray-50">
      {graphData.nodes.length > 0 ? (
        <ForceGraph2D
          width={dimensions.width}
          height={dimensions.height}
          graphData={graphData}
          nodeLabel="label"
          nodeColor={getNodeColor}
          linkColor={getEdgeColor}
          linkWidth={(link) => (link.type === "connected_to" ? 2 : 1)}
          linkDirectionalArrowLength={(link) => (link.type === "depends_on" ? 3 : 0)}
          nodeRelSize={6}
          d3VelocityDecay={0.3}
          cooldownTicks={100}
        />
      ) : (
        <div className="flex items-center justify-center h-full text-gray-500">
          No topology data available.
        </div>
      )}
    </div>
  );
}
