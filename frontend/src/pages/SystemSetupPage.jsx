import { Cpu, Database, KeyRound, Server, ShieldCheck, Terminal, Workflow } from "lucide-react";
import { StatusPill } from "../components/StatusPill.jsx";

export function SystemSetupPage({ backendConnected, systemStatus }) {
  const db = systemStatus?.database;
  const redis = systemStatus?.redis;
  const aiProviders = systemStatus?.ai_providers || [];
  const arch = systemStatus?.architecture;
  const configuredAiCount = aiProviders.filter(
    (p) => p.configured && p.provider !== "sentence-transformers"
  ).length;

  return (
    <div className="page-stack">
      <section className="cards-grid">
        <article className="card">
          <div className="card-header">
            <div className="card-title-group">
              <Server size={18} />
              <h2>FastAPI Backend</h2>
            </div>
            <StatusPill status={backendConnected ? "healthy" : "unavailable"} />
          </div>
          <p className="card-detail">
            {backendConnected
              ? systemStatus?.backend?.detail
              : "Waiting for FastAPI process on configured BACKEND_PORT."}
          </p>
        </article>

        <article className="card">
          <div className="card-header">
            <div className="card-title-group">
              <Database size={18} />
              <h2>PostgreSQL + pgvector</h2>
            </div>
            <StatusPill status={db?.status || (backendConnected ? "unavailable" : "disconnected")} />
          </div>
          <p className="card-detail">
            {db?.detail || "Backend offline — PostgreSQL status cannot be probed."}
          </p>
        </article>

        <article className="card">
          <div className="card-header">
            <div className="card-title-group">
              <Workflow size={18} />
              <h2>Redis Streams</h2>
            </div>
            <StatusPill status={redis?.status || (backendConnected ? "unavailable" : "disconnected")} />
          </div>
          <p className="card-detail">
            {redis?.detail || "Backend offline — Redis status cannot be probed."}
          </p>
        </article>

        <article className="card">
          <div className="card-header">
            <div className="card-title-group">
              <Cpu size={18} />
              <h2>AI Providers</h2>
            </div>
            <StatusPill status={configuredAiCount > 0 ? "configured" : "unconfigured"} />
          </div>
          <p className="card-detail">
            {configuredAiCount > 0
              ? `${configuredAiCount} external AI key(s) configured.`
              : "Configure OPENROUTER_API_KEY, COHERE_API_KEY, or OPENAI_API_KEY in .env."}
          </p>
        </article>
      </section>

      <section className="split-grid">
        <article className="panel">
          <div className="panel-header">
            <div className="card-title-group">
              <Terminal size={18} />
              <h2>External Service Configuration (.env)</h2>
            </div>
          </div>

          <ol className="steps-list">
            <li>
              <span className="step-num">1</span>
              <span>
                Copy <code>.env.example</code> to <code>.env</code> in the project root.
              </span>
            </li>
            <li>
              <span className="step-num">2</span>
              <span>
                Set <code>DATABASE_URL</code> (e.g., Supabase PostgreSQL with{" "}
                <code>pgvector</code> enabled) and run{" "}
                <code>.\.venv\Scripts\alembic.exe upgrade head</code>.
              </span>
            </li>
            <li>
              <span className="step-num">3</span>
              <span>
                Set <code>REDIS_URL</code> (e.g., Upstash Redis with Redis Streams support).
              </span>
            </li>
            <li>
              <span className="step-num">4</span>
              <span>
                Set <code>OPENROUTER_API_KEY</code> (and optional <code>COHERE_API_KEY</code> /{" "}
                <code>OPENAI_API_KEY</code>), <code>ADMIN_API_KEY</code>, and{" "}
                <code>WEBHOOK_SIGNING_SECRET</code>.
              </span>
            </li>
          </ol>
        </article>

        <article className="panel">
          <div className="panel-header">
            <div className="card-title-group">
              <ShieldCheck size={18} />
              <h2>Reference Architecture Parameters</h2>
            </div>
          </div>
          <dl className="spec-table">
            <div>
              <dt>Vector Store &amp; Index</dt>
              <dd>
                {arch?.database_engine || "PostgreSQL + pgvector"} ({arch?.vector_index || "HNSW"})
              </dd>
            </div>
            <div>
              <dt>Top-K Candidate Retrieval</dt>
              <dd>{arch?.candidate_top_k ?? 50}</dd>
            </div>
            <div>
              <dt>Relevance Threshold</dt>
              <dd>{arch?.relevance_threshold ?? 0.75}</dd>
            </div>
            <div>
              <dt>Max Recipients / Post</dt>
              <dd>{arch?.max_notification_recipients ?? 5}</dd>
            </div>
            <div>
              <dt>Webhook Integrity</dt>
              <dd>{arch?.webhook_signing_algorithm || "HMAC-SHA256"}</dd>
            </div>
          </dl>

          <div className="provider-list" style={{ marginTop: "1rem" }}>
            {aiProviders.map((provider) => (
              <div key={provider.provider} className="provider-row">
                <div>
                  <div className="provider-name">
                    <KeyRound size={14} />
                    <span>{provider.provider}</span>
                    <code>{provider.model}</code>
                  </div>
                  <div className="provider-role">{provider.role}</div>
                </div>
                <StatusPill status={provider.configured ? "configured" : "unconfigured"} />
              </div>
            ))}
          </div>
        </article>
      </section>
    </div>
  );
}
