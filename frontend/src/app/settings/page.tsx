'use client';

import React, { useState } from "react";
import { Save } from "lucide-react";
import { Sidebar } from "@/components/layout/Sidebar";

export default function SettingsPage() {
  const [isSaved, setIsSaved] = useState(false);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaved(true);
    setTimeout(() => setIsSaved(false), 3000);
  };

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header">
            <h1 className="page-title">Platform Settings</h1>
            <p className="page-subtitle">Configure global application behavior</p>
          </div>

          <div className="card" style={{ maxWidth: '800px' }}>
            <div className="card-header">
              <h2 className="card-title">
                Agent Parameters
              </h2>
            </div>
        
            <form className="space-y-6" onSubmit={handleSubmit}>
              <div>
                <label className="form-label">Investigation Strictness</label>
                <select className="form-input">
              <option>High (Requires extensive documentation validation)</option>
              <option>Medium (Balanced heuristics)</option>
              <option>Low (Generative inference favored)</option>
            </select>
          </div>

          <div>
            <label className="form-label">Human Approval Strategy</label>
            <select className="form-input">
              <option>Always Require Approval (Production Default)</option>
              <option>Auto-Approve Low Risk</option>
              <option>Fully Autonomous</option>
            </select>
          </div>
          
              <p className="text-xs text-muted">
                Values apply to this session only — server-side persistence for agent
                parameters is not wired up yet.
              </p>
              <div className="pt-4 flex justify-end items-center gap-4">
                {isSaved && <span className="text-sm text-success font-medium">Settings applied to this session</span>}
                <button type="submit" className="btn btn-primary">
                  <Save className="w-4 h-4" /> Apply Configuration
                </button>
              </div>
            </form>
          </div>
        </div>
      </main>
    </div>
  );
}
