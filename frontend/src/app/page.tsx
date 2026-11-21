import type { Metadata } from 'next'
import Link from 'next/link'

export const metadata: Metadata = {
  title: 'NetMind - Network Telemetry and Incident Investigation Platform',
  description:
    'Network telemetry ingestion, anomaly detection, root cause analysis, ' +
    'and incident investigation.',
}

const capabilities = [
  {
    id: 'anomaly-detection',
    title: 'Anomaly Detection',
    description:
      'Statistical and ML-based detection of metric deviations in network telemetry. ' +
      'Isolation Forest for multivariate detection, LSTM Autoencoder for temporal patterns.',
    phase: 'Phase 2',
    status: 'planned',
  },
  {
    id: 'event-correlation',
    title: 'Event Correlation',
    description:
      'Time-window correlation of alarms from multiple devices. ' +
      'Storm suppression, deduplication, and causal graph construction.',
    phase: 'Phase 4',
    status: 'planned',
  },
  {
    id: 'root-cause',
    title: 'Root Cause Analysis',
    description:
      'Ranked root cause hypotheses based on correlated events, topology position, ' +
      'and historical incident patterns.',
    phase: 'Phase 4',
    status: 'planned',
  },
  {
    id: 'blast-radius',
    title: 'Blast Radius Computation',
    description:
      'Graph ML over network topology to identify affected services and devices. ' +
      'Node2Vec embeddings with GNN failure propagation prediction.',
    phase: 'Phase 3',
    status: 'planned',
  },
  {
    id: 'rag',
    title: 'Documentation Retrieval',
    description:
      'Hybrid BM25 and dense retrieval over engineering runbooks, RFCs, and vendor documentation. ' +
      'Ranked by relevance to incident context.',
    phase: 'Phase 5',
    status: 'planned',
  },
  {
    id: 'agent',
    title: 'AI Investigation Agent',
    description:
      'LangGraph agent that reasons over telemetry, topology, and documentation. ' +
      'Produces evidence-backed reports. Privileged actions require human approval.',
    phase: 'Phase 6',
    status: 'planned',
  },
]

const techStack = [
  { layer: 'Backend', tech: 'FastAPI, Python 3.11, SQLAlchemy, Alembic' },
  { layer: 'Database', tech: 'PostgreSQL 16, TimescaleDB, pgvector' },
  { layer: 'Messaging', tech: 'Apache Kafka (Confluent)' },
  { layer: 'Cache', tech: 'Redis 7' },
  { layer: 'ML', tech: 'scikit-learn, PyTorch, MLflow, DVC' },
  { layer: 'Graph ML', tech: 'NetworkX, PyTorch Geometric, Node2Vec' },
  { layer: 'RAG', tech: 'LlamaIndex, sentence-transformers, pgvector' },
  { layer: 'Agent', tech: 'LangGraph, Ollama (local LLM)' },
  { layer: 'Frontend', tech: 'Next.js 14, TypeScript' },
  { layer: 'Infrastructure', tech: 'Docker Compose, GitHub Actions' },
]

export default function HomePage() {
  return (
    <div style={{ minHeight: '100vh', background: 'var(--color-bg-primary)' }}>
      {/* ─── Top Navigation ─────────────────────────────────────────────────── */}
      <nav className="nav">
        <div className="nav-inner">
          <Link href="/" className="nav-brand">
            NETMIND
            <span className="nav-brand-badge">Phase 1</span>
          </Link>
          <ul className="nav-links" role="list">
            <li>
              <Link href="/dashboard" className="nav-link">Dashboard</Link>
            </li>
            <li>
              <Link href="/privacy" className="nav-link">Privacy</Link>
            </li>
            <li>
              <Link href="/terms" className="nav-link">Terms</Link>
            </li>
            <li>
              <a
                href="https://github.com"
                className="nav-link"
                target="_blank"
                rel="noopener noreferrer"
              >
                Source
              </a>
            </li>
          </ul>
        </div>
      </nav>

      {/* ─── Hero ────────────────────────────────────────────────────────────── */}
      <section
        style={{
          padding: '80px 24px 64px',
          borderBottom: '1px solid var(--color-border)',
          background: 'var(--color-bg-secondary)',
        }}
        aria-labelledby="hero-heading"
      >
        <div className="container">
          <div style={{ maxWidth: '680px' }}>
            <div style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '8px',
              padding: '4px 10px',
              background: 'var(--color-info-dim)',
              border: '1px solid rgba(59,130,246,0.3)',
              borderRadius: 'var(--radius-sm)',
              marginBottom: '24px',
            }}>
              <div className="status-dot ok" />
              <span style={{ fontSize: 'var(--text-xs)', color: 'var(--color-info)', fontFamily: 'var(--font-mono)' }}>
                Phase 1 - Foundation Active
              </span>
            </div>

            <h1
              id="hero-heading"
              style={{
                fontSize: 'clamp(1.75rem, 4vw, 2.5rem)',
                fontWeight: 700,
                color: 'var(--color-text-primary)',
                letterSpacing: '-0.03em',
                lineHeight: 1.15,
                marginBottom: '20px',
              }}
            >
              Network Telemetry &
              <br />
              Incident Investigation Platform
            </h1>

            <p style={{
              fontSize: 'var(--text-lg)',
              color: 'var(--color-text-secondary)',
              lineHeight: 1.7,
              maxWidth: '560px',
              marginBottom: '36px',
            }}>
              NetMind ingests network telemetry and alarms. It provides statistical anomaly detection, 
              correlates events against network topology, and retrieves relevant engineering runbooks 
              to assist in root-cause analysis and incident investigation. Privileged configuration 
              changes require explicit human approval.
            </p>

            <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap' }}>
              <Link href="/dashboard" className="btn btn-primary" id="hero-dashboard-link">
                Open Dashboard
              </Link>
              <a
                href="#architecture"
                className="btn btn-secondary"
                id="hero-architecture-link"
              >
                View Architecture
              </a>
            </div>
          </div>

          {/* Status note - honest about development state */}
          <div style={{
            marginTop: '40px',
            padding: '12px 16px',
            background: 'var(--color-bg-elevated)',
            border: '1px solid var(--color-border)',
            borderRadius: 'var(--radius-md)',
            maxWidth: '480px',
          }}>
            <p style={{
              fontSize: 'var(--text-xs)',
              color: 'var(--color-text-muted)',
              fontFamily: 'var(--font-mono)',
              margin: 0,
            }}>
              DEVELOPMENT STATUS: Phase 1 of 10 complete.
              ML models, RAG, and agent components are not yet implemented.
              No production deployment exists.
              No fabricated benchmarks are claimed.
            </p>
          </div>
        </div>
      </section>

      {/* ─── Capabilities ────────────────────────────────────────────────────── */}
      <section
        style={{ padding: '64px 24px', borderBottom: '1px solid var(--color-border)' }}
        aria-labelledby="capabilities-heading"
      >
        <div className="container">
          <h2
            id="capabilities-heading"
            style={{
              fontSize: 'var(--text-sm)',
              fontWeight: 600,
              color: 'var(--color-text-muted)',
              textTransform: 'uppercase',
              letterSpacing: '0.08em',
              marginBottom: '32px',
            }}
          >
            System Capabilities
          </h2>

          <div className="grid-3" role="list">
            {capabilities.map((cap) => (
              <article
                key={cap.id}
                id={cap.id}
                className="card"
                role="listitem"
                style={{ opacity: cap.status === 'planned' ? 0.7 : 1 }}
              >
                <div style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'flex-start',
                  marginBottom: '12px',
                }}>
                  <h3 style={{ fontSize: 'var(--text-sm)', fontWeight: 600, color: 'var(--color-text-primary)' }}>
                    {cap.title}
                  </h3>
                  <span className="badge badge-neutral" style={{ flexShrink: 0, marginLeft: '8px' }}>
                    {cap.phase}
                  </span>
                </div>
                <p style={{ fontSize: 'var(--text-sm)', color: 'var(--color-text-muted)', lineHeight: 1.6 }}>
                  {cap.description}
                </p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* ─── Architecture ────────────────────────────────────────────────────── */}
      <section
        id="architecture"
        style={{ padding: '64px 24px', borderBottom: '1px solid var(--color-border)' }}
        aria-labelledby="architecture-heading"
      >
        <div className="container">
          <h2
            id="architecture-heading"
            style={{
              fontSize: 'var(--text-sm)',
              fontWeight: 600,
              color: 'var(--color-text-muted)',
              textTransform: 'uppercase',
              letterSpacing: '0.08em',
              marginBottom: '32px',
            }}
          >
            Technology Stack
          </h2>

          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <table className="data-table" aria-label="Technology stack by layer">
              <thead>
                <tr>
                  <th scope="col" style={{ width: '160px' }}>Layer</th>
                  <th scope="col">Technologies</th>
                </tr>
              </thead>
              <tbody>
                {techStack.map((item) => (
                  <tr key={item.layer}>
                    <td style={{ color: 'var(--color-text-secondary)', fontWeight: 500 }}>
                      {item.layer}
                    </td>
                    <td style={{ fontFamily: 'var(--font-mono)', fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                      {item.tech}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div style={{ marginTop: '16px' }}>
            <a
              href="/docs/architecture"
              className="btn btn-secondary btn-sm"
              id="architecture-docs-link"
            >
              Full Architecture Document
            </a>
          </div>
        </div>
      </section>

      {/* ─── Footer ──────────────────────────────────────────────────────────── */}
      <footer
        style={{
          padding: '32px 24px',
          borderTop: '1px solid var(--color-border)',
        }}
        role="contentinfo"
      >
        <div className="container">
          <div style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: '16px',
          }}>
            <div>
              <span style={{ fontWeight: 700, color: 'var(--color-text-primary)', fontSize: 'var(--text-sm)' }}>
                NETMIND
              </span>
              <span style={{ color: 'var(--color-text-muted)', fontSize: 'var(--text-xs)', marginLeft: '12px' }}>
                Engineering project. Not production software.
              </span>
            </div>
            <nav aria-label="Footer navigation">
              <ul style={{ display: 'flex', gap: '16px', listStyle: 'none', margin: 0, padding: 0 }}>
                <li>
                  <Link href="/privacy" style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                    Privacy Policy
                  </Link>
                </li>
                <li>
                  <Link href="/terms" style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-muted)' }}>
                    Terms of Use
                  </Link>
                </li>
              </ul>
            </nav>
          </div>
        </div>
      </footer>
    </div>
  )
}
