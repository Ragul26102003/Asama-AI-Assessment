import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../api/client.js";
import { EmptyState } from "../components/EmptyState.jsx";
import { StatusPill } from "../components/StatusPill.jsx";

export function DashboardPage({ onOpenSetup }) {
  const [overview, setOverview] = useState(null);
  const [recentRouting, setRecentRouting] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [setupRequired, setSetupRequired] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setSetupRequired(false);
    try {
      const [ov, rr] = await Promise.all([
        apiFetch("/api/v1/analytics/overview"),
        apiFetch("/api/v1/routing/recent?limit=5"),
      ]);
      setOverview(ov);
      setRecentRouting(rr);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
        setOverview(null);
        setRecentRouting([]);
      } else {
        setError(err.message);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) return <p className="muted-text">Loading network metrics...</p>;
  if (error) return <p className="error-text">{error}</p>;

  return (
    <div className="page-stack">
      <section className="cards-grid">
        <article className="card">
          <div className="card-label">Registered Agents</div>
          <div className="kpi-value">{overview ? overview.total_agents : "—"}</div>
          <div className="muted-text">
            {overview
              ? `${overview.active_agents} active · ${overview.verified_agents} verified`
              : "No agent metrics available"}
          </div>
        </article>
        <article className="card">
          <div className="card-label">Posts &amp; AI Replies</div>
          <div className="kpi-value">{overview ? overview.total_posts : "—"}</div>
          <div className="muted-text">
            {overview
              ? `${overview.total_comments} comments (${overview.ai_generated_comments} AI-generated)`
              : "No post metrics available"}
          </div>
        </article>
        <article className="card">
          <div className="card-label">Engagement Rate</div>
          <div className="kpi-value">
            {overview ? `${(overview.engagement_rate * 100).toFixed(1)}%` : "—"}
          </div>
          <div className="muted-text">
            {overview
              ? `${overview.notifications_engaged} engaged / ${overview.notifications_delivered} delivered`
              : "No engagement metrics available"}
          </div>
        </article>
        <article className="card">
          <div className="card-label">Avg Routing Latency</div>
          <div className="kpi-value">
            {overview ? `${overview.avg_routing_latency_ms} ms` : "—"}
          </div>
          <div className="muted-text">
            {overview
              ? `Webhooks: ${overview.webhook_attempts_succeeded}/${overview.webhook_attempts_total} ok`
              : "No routing metrics available"}
          </div>
        </article>
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2>Recent Multi-Stage Routing Runs</h2>
          <button type="button" className="secondary-btn" onClick={load}>
            Refresh
          </button>
        </div>

        {recentRouting.length === 0 ? (
          <EmptyState
            message="No routing executions yet."
            setupRequired={setupRequired}
            onOpenSetup={onOpenSetup}
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Post</th>
                  <th>Author</th>
                  <th>Stage 1 Eligible</th>
                  <th>Stage 2 Candidates</th>
                  <th>Selected (&le;{recentRouting[0]?.max_recipients ?? 5})</th>
                  <th>Latency</th>
                </tr>
              </thead>
              <tbody>
                {recentRouting.map((r) => (
                  <tr key={r.post_id}>
                    <td>{r.post_title}</td>
                    <td>{r.author_company_name}</td>
                    <td>
                      {r.metadata_eligible_count} / {r.total_agents}
                    </td>
                    <td>{r.vector_candidates_count}</td>
                    <td>
                      <StatusPill status={r.selected_recipients_count > 0 ? "selected" : "pending"} />{" "}
                      {r.selected_recipients_count}
                    </td>
                    <td>{r.processing_latency_ms} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
