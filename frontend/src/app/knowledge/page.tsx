"use client";

import React, { useEffect, useState } from "react";
import { FileText, Database, Plus } from "lucide-react";
import { Sidebar } from "@/components/layout/Sidebar";
import { API_BASE, apiFetch, getToken } from "@/lib/api";

export default function KnowledgeBasePage() {
  const [documents, setDocuments] = useState<{ title: string; type: string; size: string; updated: string }[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState<{ message: string; type: 'success' | 'error' | null } | null>(null);
  const [loadingDocs, setLoadingDocs] = useState(true);

  useEffect(() => {
    async function loadDocs() {
      try {
        // Knowledge Base has no list endpoint yet; seed with empty state until Qdrant inventory API exists.
        setLoadingDocs(false);
      } catch {
        setLoadingDocs(false);
      }
    }
    loadDocs();
  }, []);

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setIsUploading(true);
    setUploadStatus(null);

    try {
      // The RAG ingest endpoint takes JSON ({text, metadata, allowed_roles}), not a raw
      // file upload. Read text-like documents as text; binary formats can't be embedded.
      const ext = file.name.split('.').pop()?.toLowerCase() || '';
      const isText = ['md', 'txt', 'json', 'yaml', 'yml', 'csv', 'log', 'rst'].includes(ext);
      if (!isText) {
        throw new Error('Only text documents (.md, .txt, .json, .yaml, .csv, .log) can be ingested into Qdrant.');
      }

      const text = await file.text();
      if (!text.trim()) throw new Error('The file is empty.');

      // Ensure we have a fresh access token (refreshed from the HttpOnly cookie if needed).
      await apiFetch("/api/v1/health");

      const response = await fetch(`${API_BASE}/api/v1/rag/ingest`, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${getToken() ?? ""}`,
        },
        body: JSON.stringify({
          text,
          metadata: { source: file.name, size_bytes: file.size },
          allowed_roles: ["viewer", "engineer", "admin"],
        }),
      });

      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || err.message || `Upload failed: HTTP ${response.status}`);
      }

      const result = await response.json();
      setDocuments((prev) => [
        { title: file.name, type: file.name.split('.').pop()?.toUpperCase() || 'UNKNOWN', size: (file.size / 1024).toFixed(1) + ' KB', updated: 'Just now' },
        ...prev,
      ]);
      setUploadStatus({ message: `Ingested ${result.chunks_ingested ?? 0} chunks into the vector store`, type: 'success' });
    } catch (err: any) {
      setUploadStatus({ message: err.message || "Failed to upload document", type: 'error' });
    } finally {
      setIsUploading(false);
      e.target.value = "";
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
              <p className="page-subtitle">Upload runbooks and documentation used by the RAG system</p>
            </div>
          </div>

          {uploadStatus && (
            <div className={`p-4 rounded mb-6 ${uploadStatus.type === 'success' ? 'bg-green-50 border border-green-100 text-green-800' : 'bg-red-50 border border-red-100 text-red-800'}`}>
              {uploadStatus.message}
            </div>
          )}

          <div className="card" style={{ padding: '24px', marginBottom: '32px' }}>
            <div className="flex items-center gap-4">
              <label className="flex items-center gap-2 cursor-pointer font-medium text-primary border border-gray-300 rounded px-4 py-2 hover:bg-gray-50 transition-colors">
                <Plus className="w-4 h-4" /> {isUploading ? "Uploading..." : "Upload Document"}
                <input type="file" className="hidden" onChange={handleFileChange} disabled={isUploading} />
              </label>
            </div>
            <p className="text-xs text-muted mt-2">
              Supported: .md, .txt, .json, .yaml, .csv, .log. Documents are embedded and stored in Qdrant with RBAC filtering.
            </p>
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
                {loadingDocs ? (
                  <tr><td colSpan={4} className="p-8 text-center text-muted">Loading...</td></tr>
                ) : documents.length === 0 ? (
                  <tr><td colSpan={4} className="p-8 text-center text-muted">No documents uploaded yet.</td></tr>
                ) : (
                  documents.map((doc, i) => (
                    <tr key={i}>
                      <td className="text-info font-medium hover:underline cursor-pointer flex items-center gap-2">
                        <FileText className="w-4 h-4 text-muted" />
                        {doc.title}
                      </td>
                      <td className="text-secondary">{doc.type}</td>
                      <td className="text-secondary">{doc.size}</td>
                      <td className="text-muted">{doc.updated}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="card" style={{ display: 'flex', alignItems: 'flex-start', gap: '16px', background: 'var(--color-bg-elevated)' }}>
            <Database className="w-6 h-6 text-info mt-1" />
            <div>
              <h3 className="text-sm font-bold text-primary">Vector Store Sync Status</h3>
              <p className="text-sm text-secondary mt-1">
                Qdrant vector store connected. {documents.length} document{documents.length === 1 ? '' : 's'} uploaded this session.
              </p>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
