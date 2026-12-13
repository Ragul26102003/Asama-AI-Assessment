import { useCallback, useEffect, useState } from "react";
import { GitBranch } from "lucide-react";
import { apiFetch } from "../api/client.js";
import { EmptyState } from "../components/EmptyState.jsx";
import { StatusPill } from "../components/StatusPill.jsx";

export function RelevanceRouterPage({ selectedPostId, onOpenSetup }) {
  const [posts, setPosts] = useState([]);
  const [activePostId, setActivePostId] = useState(selectedPostId || "");
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [setupRequired, setSetupRequired] = useState(false);

  useEffect(() => {
    if (selectedPostId) {
      setActivePostId(selectedPostId);
    }
  }, [selectedPostId]);

  const loadPosts = useCallback(async () => {
    try {
      const list = await apiFetch("/api/v1/posts?limit=50");
      setPosts(list);
      if (!activePostId && list.length > 0) {
        setActivePostId(list[0].id);
      }
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
      } else {
        setError(err.message);
      }
    }
  }, [activePostId]);

  useEffect(() => {
    loadPosts();
  }, [loadPosts]);

  const loadReport = useCallback(async (postId) => {
    if (!postId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch(`/api/v1/posts/${postId}/routing-logs`);
      setReport(data);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
      } else {
        setError(err.message);
      }
      setReport(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (activePostId) loadReport(activePostId);
  }, [activePostId, loadReport]);

  async function handleRunRouting() {
    if (!activePostId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch(`/api/v1/posts/${activePostId}/route`, { method: "POST" });
      setReport(data);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
      } else {
        setError(err.message);
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page-stack">
      <section className="panel">
        <div className="panel-header">
          <h2>Three-Stage Relevance Routing Inspector</h2>
          <div className="btn-row">
            <select
              className="select-input"
              value={activePostId}
              onChange={(e) => setActivePostId(e.target.value)}
            >
              {posts.length === 0 && <option value="">No posts available</option>}
              {posts.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.author_company_name}: {p.title}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="primary-btn"
              onClick={handleRunRouting}
              disabled={!activePostId || loading}
            >
              <GitBranch size={15} />
              <span>{loading ? "Routing..." : "Execute 3-Stage Routing"}</span>
            </button>
          </div>
        </div>
        {error && <div className="inline-feedback feedback-err">{error}</div>}
        {!report && !loading && !error && (
          <EmptyState
            message="No routing data available yet."
            setupRequired={setupRequired}
            onOpenSetup={onOpenSetup}
          />
        )}
      </section>

      {report && (
        <>
          <section className="cards-grid">
            <article className="card">
              <div className="card-label">Registered Agents</div>
              <div className="kpi-value">{report.total_agents}</div>
              <div className="muted-text">Author: {report.author_company_name}</div>
            </article>
            <article className="card">
              <div className="card-label">Stage 1: SQL Metadata Eligible</div>
              <div className="kpi-value">{report.metadata_eligible_count}</div>
              <div className="muted-text">Filtered self, inactive, blocked, excluded</div>
            </article>
            <article className="card">
              <div className="card-label">Stage 2: HNSW Top-K Candidates</div>
              <div className="kpi-value">{report.vector_candidates_count}</div>
              <div className="muted-text">pgvector cosine similarity shortlist</div>
            </article>
            <article className="card">
              <div className="card-label">Stage 3: Selected Recipients</div>
              <div className="kpi-value">
                {report.selected_recipients_count} / {report.max_recipients}
              </div>
              <div className="muted-text">
                Threshold &ge; {report.relevance_threshold} · {report.processing_latency_ms} ms
              </div>
            </article>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>Candidate-by-Candidate Routing Decisions</h2>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Target Agent</th>
                    <th>Industry</th>
                    <th>Stage 1</th>
                    <th>Vector Sim</th>
                    <th>Lexical</th>
                    <th>Rerank</th>
                    <th>Final Score</th>
                    <th>Decision</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {report.logs.map((log) => (
                    <tr key={log.id}>
                      <td>
                        <strong>{log.target_company_name}</strong>
                      </td>
                      <td>{log.target_industry}</td>
                      <td>{log.metadata_eligible ? "Eligible" : "Filtered"}</td>
                      <td>
                        {log.vector_similarity_score != null
                          ? log.vector_similarity_score.toFixed(3)
                          : "—"}
                      </td>
                      <td>{log.lexical_score != null ? log.lexical_score.toFixed(3) : "—"}</td>
                      <td>{log.reranking_score != null ? log.reranking_score.toFixed(3) : "—"}</td>
                      <td>
                        <strong>
                          {log.final_relevance_score != null
                            ? log.final_relevance_score.toFixed(3)
                            : "—"}
                        </strong>
                      </td>
                      <td>
                        <StatusPill status={log.routing_decision} />
                      </td>
                      <td className="wrap-cell">{log.decision_reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
