import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../api/client.js";
import { EmptyState } from "../components/EmptyState.jsx";
import { StatusPill } from "../components/StatusPill.jsx";

export function EventStreamsPage({ onOpenSetup }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [setupRequired, setSetupRequired] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setSetupRequired(false);
    try {
      const res = await apiFetch("/api/v1/events/streams");
      setData(res);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
        setData(null);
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

  if (loading) return <p className="muted-text">Loading event streams...</p>;
  if (error) return <p className="error-text">{error}</p>;

  const redisConnected = Boolean(data?.redis?.connected);
  const workerAlive = Boolean(data?.redis?.worker_alive);
  const streams = data?.redis?.streams || [];
  const outboxEvents = data?.outbox_events || [];

  return (
    <div className="page-stack">
      <section className="cards-grid">
        <article className="card">
          <div className="card-label">Redis Streams</div>
          <div style={{ marginTop: "0.4rem" }}>
            <StatusPill
              status={
                redisConnected ? "healthy" : data?.redis?.configured ? "unavailable" : "unconfigured"
              }
            />
          </div>
          <div className="muted-text" style={{ marginTop: "0.5rem" }}>
            {redisConnected ? "Streams ready" : "Disconnected"}
          </div>
        </article>
        <article className="card">
          <div className="card-label">Routing Worker Status</div>
          <div style={{ marginTop: "0.4rem" }}>
            <StatusPill status={workerAlive ? "healthy" : "pending"} />
          </div>
          <div className="muted-text" style={{ marginTop: "0.5rem" }}>
            {data?.redis?.worker_last_heartbeat
              ? `Heartbeat: ${data.redis.worker_last_heartbeat}`
              : "No active worker"}
          </div>
        </article>
        {streams.map((st) => (
          <article key={st.stream} className="card">
            <div className="card-label">
              <code>{st.stream}</code>
            </div>
            <div className="kpi-value">{st.length}</div>
            <div className="muted-text">Pending in consumer groups: {st.pending}</div>
          </article>
        ))}
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2>Transactional Outbox Events</h2>
          <button type="button" className="secondary-btn" onClick={load}>
            Refresh
          </button>
        </div>
        {outboxEvents.length === 0 ? (
          <EmptyState
            message="No stream events yet."
            setupRequired={setupRequired || !redisConnected}
            onOpenSetup={onOpenSetup}
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Event Type</th>
                  <th>Aggregate ID</th>
                  <th>Status</th>
                  <th>Retries</th>
                  <th>Last Error</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {outboxEvents.map((ev) => (
                  <tr key={ev.id}>
                    <td>
                      <code>{ev.event_type}</code>
                    </td>
                    <td>
                      <code>{ev.aggregate_id.slice(0, 8)}...</code>
                    </td>
                    <td>
                      <StatusPill status={ev.status} />
                    </td>
                    <td>{ev.retry_count}</td>
                    <td className="wrap-cell">{ev.last_error || "—"}</td>
                    <td>{new Date(ev.created_at).toLocaleString()}</td>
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
