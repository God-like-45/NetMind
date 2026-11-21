import React from "react";

export default function TermsConditionsPage() {
  return (
    <div className="p-8 max-w-3xl mx-auto h-full overflow-y-auto">
      <h1 className="text-2xl font-bold text-gray-900 mb-6">Terms and Conditions</h1>
      
      <div className="prose prose-sm text-gray-700">
        <p className="mb-4 text-gray-500">Effective Date: October 1, 2026</p>
        
        <h2 className="text-lg font-semibold text-gray-900 mt-6 mb-2">1. Use of the Platform</h2>
        <p className="mb-4">
          NetMind is provided as an operational intelligence platform. Users must comply with all internal IT security policies when utilizing diagnostic tools or accessing sensitive network telemetry.
        </p>
        
        <h2 className="text-lg font-semibold text-gray-900 mt-6 mb-2">2. Automated Recommendations</h2>
        <p className="mb-4">
          Machine Learning predictions and AI-generated runbook recommendations are provided as operational guidance. Human operators maintain final accountability for configuration changes applied to the network infrastructure.
        </p>

        <h2 className="text-lg font-semibold text-gray-900 mt-6 mb-2">3. Liability</h2>
        <p className="mb-4">
          The software is provided "as is", without warranty of any kind. In no event shall the developers or copyright holders be liable for network outages resulting from actions taken based on platform insights.
        </p>
      </div>
    </div>
  );
}
