'use client';

import React, { useState, useRef } from "react";
import { FileText, Database, Plus } from "lucide-react";
import { Sidebar } from "@/components/layout/Sidebar";

export default function KnowledgeBasePage() {
  const [documents, setDocuments] = useState([
    { title: "BGP Flapping Runbook", type: "Markdown", size: "12 KB", updated: "2 days ago" },
    { title: "Core Switch Upgrade Guide", type: "PDF", size: "1.4 MB", updated: "1 week ago" },
    { title: "OOS Alerting Thresholds", type: "CSV", size: "4 KB", updated: "3 weeks ago" },
  ]);
  const [isUploading, setIsUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleUploadClick = () => {
    fileInputRef.current?.click();
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      setIsUploading(true);
      // Simulate upload delay
      setTimeout(() => {
        const newDoc = {
          title: file.name,
          type: file.name.split('.').pop()?.toUpperCase() || 'UNKNOWN',
          size: (file.size / 1024).toFixed(1) + ' KB',
          updated: 'Just now'
        };
        setDocuments([newDoc, ...documents]);
        setIsUploading(false);
      }, 1000);
    }
  };

  return (
    <div className="app-layout">
      <Sidebar />
      <main className="main-content" id="main-content">
        <div className="main-content-inner">
          <div className="page-header flex justify-between items-center">
            <div>
              <h1 className="page-title">Engineering Knowledge Base</h1>
              <p className="page-subtitle">Manage runbooks and documentation used by the RAG system</p>
            </div>
            <input 
              type="file" 
              ref={fileInputRef} 
              className="hidden" 
              onChange={handleFileChange} 
            />
            <button 
              onClick={handleUploadClick}
              disabled={isUploading}
              className="btn btn-primary"
            >
              <Plus className="w-4 h-4" /> {isUploading ? "Uploading..." : "Upload Document"}
            </button>
          </div>

          <div className="card" style={{ padding: 0, overflow: 'hidden', marginBottom: '32px' }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Document Title</th>
                  <th>Format</th>
                  <th>Size</th>
                  <th>Last Updated</th>
                </tr>
              </thead>
              <tbody>
            {documents.map((doc, i) => (
              <tr key={i}>
                <td className="text-info font-medium hover:underline cursor-pointer flex items-center gap-2">
                  <FileText className="w-4 h-4 text-muted" />
                  {doc.title}
                </td>
                <td className="text-secondary">{doc.type}</td>
                <td className="text-secondary">{doc.size}</td>
                <td className="text-muted">{doc.updated}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card" style={{ display: 'flex', alignItems: 'flex-start', gap: '16px', background: 'var(--color-bg-elevated)' }}>
        <Database className="w-6 h-6 text-info mt-1" />
        <div>
          <h3 className="text-sm font-bold text-primary">Vector Store Sync Status</h3>
          <p className="text-sm text-secondary mt-1">
            Qdrant embeddings are up to date. {documents.length + 139} documents currently indexed across 4 collections.
          </p>
        </div>
      </div>
        </div>
      </main>
    </div>
  );
}
