import React from "react";

export default function PrivacyPolicyPage() {
  return (
    <div className="p-8 max-w-3xl mx-auto h-full overflow-y-auto">
      <h1 className="text-2xl font-bold text-gray-900 mb-6">Privacy Policy</h1>
      
      <div className="prose prose-sm text-gray-700">
        <p className="mb-4 text-gray-500">Last updated: October 1, 2026</p>
        
        <h2 className="text-lg font-semibold text-gray-900 mt-6 mb-2">1. Data Collection</h2>
        <p className="mb-4">
          NetMind collects network telemetry, configuration states, topology mappings, and diagnostic logs exclusively for the purpose of operating the anomaly detection and incident resolution platform.
        </p>
        
        <h2 className="text-lg font-semibold text-gray-900 mt-6 mb-2">2. Local Processing</h2>
        <p className="mb-4">
          All machine learning inference and Generative AI processing occur locally within the deployment boundary. No operational network data is transmitted to external API providers unless explicitly configured by the system administrator.
        </p>

        <h2 className="text-lg font-semibold text-gray-900 mt-6 mb-2">3. Audit Logging</h2>
        <p className="mb-4">
          For security and compliance, immutable audit logs record user actions, tool executions, and data access requests. These logs are retained according to the organization's configured retention policy.
        </p>

        <h2 className="text-lg font-semibold text-gray-900 mt-6 mb-2">4. Access Control</h2>
        <p className="mb-4">
          Access to telemetry and incident data is restricted via Role-Based Access Control (RBAC). Your administrator determines your specific access tier (Viewer, Engineer, Incident Commander, or Admin).
        </p>
      </div>
    </div>
  );
}
