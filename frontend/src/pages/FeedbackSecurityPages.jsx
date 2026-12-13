import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../api/client.js";
import { EmptyState } from "../components/EmptyState.jsx";
import { StatusPill } from "../components/StatusPill.jsx";

export function FeedbackPage({ onOpenSetup }) {
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [setupRequired, setSetupRequired] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setSetupRequired(false);
    try {
      const data = await apiFetch("/api/v1/feedback/history");
      setHistory(data);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
        setHistory([]);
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

  if (loading) return <p className="muted-text">Loading feedback history...</p>;
  if (error) return <p className="error-text">{error}</p>;

  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Closed-Loop Preference Learning History</h2>
        <button type="button" className="secondary-btn" onClick={load}>
          Refresh
        </button>
      </div>
      {history.length === 0 ? (
        <EmptyState
          message="No feedback records yet."
          setupRequired={setupRequired}
          onOpenSetup={onOpenSetup}
        />
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Agent</th>
                <th>Signal</th>
                <th>Preference Updated</th>
                <th>Drift Delta</th>
                <th>Notes</th>
                <th>Recorded</th>
              </tr>
            </thead>
            <tbody>
              {history.map((fb) => (
                <tr key={fb.id}>
                  <td>
                    <strong>{fb.agent_company_name}</strong>
                  </td>
                  <td>
                    <StatusPill status={fb.signal} />
                  </td>
                  <td>{fb.preference_updated ? "Yes (Normalized)" : "No"}</td>
                  <td>{fb.drift_delta != null ? fb.drift_delta.toFixed(4) : "—"}</td>
                  <td className="wrap-cell">{fb.notes || "—"}</td>
                  <td>{new Date(fb.created_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function SecurityPage({ onOpenSetup }) {
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [setupRequired, setSetupRequired] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setSetupRequired(false);
    try {
      const data = await apiFetch("/api/v1/security/audit-logs");
      setLogs(data);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
        setLogs([]);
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

  if (loading) return <p className="muted-text">Loading security audit logs...</p>;
  if (error) return <p className="error-text">{error}</p>;

  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Security, Moderation &amp; Audit Logs</h2>
        <button type="button" className="secondary-btn" onClick={load}>
          Refresh
        </button>
      </div>
      {logs.length === 0 ? (
        <EmptyState
          message="No security audit events yet."
          setupRequired={setupRequired}
          onOpenSetup={onOpenSetup}
        />
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Event Type</th>
                <th>Severity</th>
                <th>Target</th>
                <th>Detail</th>
                <th>Timestamp</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((entry) => (
                <tr key={entry.id}>
                  <td>
                    <code>{entry.event_type}</code>
                  </td>
                  <td>
                    <StatusPill status={entry.severity === "high" ? "failed" : "healthy"} />
                  </td>
                  <td>{entry.target_resource || "—"}</td>
                  <td className="wrap-cell">{entry.detail}</td>
                  <td>{new Date(entry.created_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
