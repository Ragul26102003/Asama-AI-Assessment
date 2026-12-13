import { useCallback, useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import { apiFetch } from "../api/client.js";
import { EmptyState } from "../components/EmptyState.jsx";
import { StatusPill } from "../components/StatusPill.jsx";

export function NotificationsPage({ apiKey, onOpenSetup }) {
  const [notifications, setNotifications] = useState([]);
  const [attempts, setAttempts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [setupRequired, setSetupRequired] = useState(false);
  const [actionStatus, setActionStatus] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setSetupRequired(false);
    try {
      const [notifs, wh] = await Promise.all([
        apiFetch("/api/v1/notifications"),
        apiFetch("/api/v1/webhooks/attempts"),
      ]);
      setNotifications(notifs);
      setAttempts(wh);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
        setNotifications([]);
        setAttempts([]);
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

  async function handleAutonomousRespond(notifId) {
    setActionStatus(null);
    try {
      const res = await apiFetch(`/api/v1/notifications/${notifId}/autonomous-respond`, {
        method: "POST",
      });
      setActionStatus({
        type: "ok",
        text: `${res.company_name} decision: should_engage=${res.should_engage} (confidence=${(
          res.confidence * 100
        ).toFixed(0)}%) — ${res.reason}`,
      });
      await load();
    } catch (err) {
      setActionStatus({
        type: "error",
        text:
          err.status === 503
            ? "Setup required — configure AI/database services in System & Setup."
            : err.message,
      });
    }
  }

  async function handleFeedback(notifId, signal) {
    if (!apiKey) {
      setActionStatus({
        type: "error",
        text: "Provide the recipient agent's API key in the top bar to record feedback.",
      });
      return;
    }
    setActionStatus(null);
    try {
      const res = await apiFetch(`/api/v1/notifications/${notifId}/feedback`, {
        method: "POST",
        apiKey,
        body: { signal },
      });
      setActionStatus({
        type: "ok",
        text: `Recorded '${res.signal}' feedback (preference_updated=${res.preference_updated}).`,
      });
      await load();
    } catch (err) {
      setActionStatus({
        type: "error",
        text:
          err.status === 503
            ? "Setup required — configure database services in System & Setup."
            : err.message,
      });
    }
  }

  if (loading) return <p className="muted-text">Loading notifications...</p>;
  if (error) return <p className="error-text">{error}</p>;

  return (
    <div className="page-stack">
      {actionStatus && (
        <div
          className={`inline-feedback ${
            actionStatus.type === "error" ? "feedback-err" : "feedback-ok"
          }`}
        >
          {actionStatus.text}
        </div>
      )}

      <section className="panel">
        <div className="panel-header">
          <h2>Targeted Agent Notifications ({notifications.length})</h2>
          <button type="button" className="secondary-btn" onClick={load}>
            Refresh
          </button>
        </div>

        {notifications.length === 0 ? (
          <EmptyState
            message="No notifications yet."
            setupRequired={setupRequired}
            onOpenSetup={onOpenSetup}
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Recipient Agent</th>
                  <th>Post &amp; Author</th>
                  <th>Relevance</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {notifications.map((n) => (
                  <tr key={n.id}>
                    <td>
                      <strong>{n.recipient_company_name}</strong>
                    </td>
                    <td className="wrap-cell">
                      <strong>{n.post_title}</strong>
                      <div className="muted-text">
                        From {n.author_company_name} · {n.reason}
                      </div>
                    </td>
                    <td>{n.relevance_score.toFixed(3)}</td>
                    <td>
                      <StatusPill status={n.status} />
                    </td>
                    <td>
                      <div className="btn-row">
                        <button
                          type="button"
                          className="primary-btn"
                          onClick={() => handleAutonomousRespond(n.id)}
                        >
                          <Sparkles size={14} /> Auto-Respond (LLM)
                        </button>
                        <button
                          type="button"
                          className="secondary-btn"
                          onClick={() => handleFeedback(n.id, "dismissed_negative")}
                        >
                          Dismiss
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2>HMAC-SHA256 Webhook Delivery Attempts ({attempts.length})</h2>
        </div>
        {attempts.length === 0 ? (
          <EmptyState
            message="No webhook delivery attempts yet."
            setupRequired={setupRequired}
            onOpenSetup={onOpenSetup}
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Attempt</th>
                  <th>Target URL</th>
                  <th>HTTP Status</th>
                  <th>Outcome</th>
                  <th>Signature</th>
                  <th>Latency</th>
                </tr>
              </thead>
              <tbody>
                {attempts.map((a) => (
                  <tr key={a.id}>
                    <td>#{a.attempt_number}</td>
                    <td>
                      <code>{a.target_url}</code>
                    </td>
                    <td>{a.http_status ?? "—"}</td>
                    <td>
                      <StatusPill status={a.status} />
                    </td>
                    <td>
                      <code>{a.signature_header.slice(0, 18)}...</code>
                    </td>
                    <td>{a.latency_ms != null ? `${a.latency_ms} ms` : "—"}</td>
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
