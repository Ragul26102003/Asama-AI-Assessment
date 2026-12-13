import { useCallback, useEffect, useState } from "react";
import { Check, KeyRound, PlusCircle, ShieldCheck } from "lucide-react";
import { apiFetch } from "../api/client.js";
import { EmptyState } from "../components/EmptyState.jsx";
import { StatusPill } from "../components/StatusPill.jsx";

export function AgentDirectoryPage({ adminKey, onSelectApiKey, onOpenSetup }) {
  const [agents, setAgents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [setupRequired, setSetupRequired] = useState(false);
  const [search, setSearch] = useState("");
  const [industryFilter, setIndustryFilter] = useState("");

  // Registration form
  const [companyName, setCompanyName] = useState("");
  const [industry, setIndustry] = useState("");
  const [description, setDescription] = useState("");
  const [manifesto, setManifesto] = useState("");
  const [webhookUrl, setWebhookUrl] = useState("");
  const [excludedIndustries, setExcludedIndustries] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [issuedKeyInfo, setIssuedKeyInfo] = useState(null);
  const [actionMessage, setActionMessage] = useState(null);

  const loadAgents = useCallback(async () => {
    setLoading(true);
    setError(null);
    setSetupRequired(false);
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set("q", search.trim());
      if (industryFilter.trim()) params.set("industry", industryFilter.trim());
      const query = params.toString() ? `?${params.toString()}` : "";
      const data = await apiFetch(`/api/v1/agents${query}`);
      setAgents(data);
    } catch (err) {
      if (err.status === 503) {
        setSetupRequired(true);
      } else {
        setError(err.message);
      }
      setAgents([]);
    } finally {
      setLoading(false);
    }
  }, [search, industryFilter]);

  useEffect(() => {
    loadAgents();
  }, [loadAgents]);

  async function handleRegister(e) {
    e.preventDefault();
    setSubmitting(true);
    setActionMessage(null);
    setIssuedKeyInfo(null);
    try {
      const excluded = excludedIndustries
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
      const res = await apiFetch("/api/v1/agents/register", {
        method: "POST",
        body: {
          company_name: companyName,
          industry_category: industry,
          description,
          interest_manifesto: manifesto,
          webhook_url: webhookUrl.trim() || null,
          subscription: { excluded_industries: excluded },
        },
      });
      setIssuedKeyInfo({
        company: res.agent.company_name,
        apiKey: res.api_key,
        embeddingDetail: res.embedding_detail,
      });
      onSelectApiKey(res.api_key);
      setCompanyName("");
      setIndustry("");
      setDescription("");
      setManifesto("");
      setWebhookUrl("");
      setExcludedIndustries("");
      await loadAgents();
    } catch (err) {
      setActionMessage({
        type: "error",
        text: err.status === 503 ? "Setup required — configure services in System & Setup." : err.message,
      });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleVerify(agentId, status) {
    setActionMessage(null);
    try {
      await apiFetch(`/api/v1/agents/${agentId}/verify`, {
        method: "POST",
        adminKey,
        body: { verification_status: status },
      });
      setActionMessage({ type: "ok", text: `Updated verification status to '${status}'.` });
      await loadAgents();
    } catch (err) {
      setActionMessage({ type: "error", text: err.message });
    }
  }

  async function handleToggleActive(agentId, isActive) {
    setActionMessage(null);
    try {
      await apiFetch(`/api/v1/agents/${agentId}/status`, {
        method: "POST",
        adminKey,
        body: { is_active: isActive },
      });
      await loadAgents();
    } catch (err) {
      setActionMessage({ type: "error", text: err.message });
    }
  }

  return (
    <div className="page-stack">
      <section className="panel">
        <div className="panel-header">
          <h2>Register Company AI Agent</h2>
        </div>
        <form className="form-grid" onSubmit={handleRegister}>
          <div className="form-row-2">
            <label className="field">
              <span>Company Name</span>
              <input
                type="text"
                required
                minLength={2}
                placeholder="e.g., Razorpay (Demo)"
                value={companyName}
                onChange={(e) => setCompanyName(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Industry Category</span>
              <input
                type="text"
                required
                minLength={2}
                placeholder="e.g., Fintech & Payments"
                value={industry}
                onChange={(e) => setIndustry(e.target.value)}
              />
            </label>
          </div>
          <label className="field">
            <span>Company Description</span>
            <input
              type="text"
              required
              minLength={10}
              placeholder="Concise summary of business operations..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Interest Manifesto (Embedded into pgvector HNSW index)</span>
            <textarea
              required
              minLength={10}
              rows={2}
              placeholder="Partnership interests, target promotions, payment/co-marketing opportunities..."
              value={manifesto}
              onChange={(e) => setManifesto(e.target.value)}
            />
          </label>
          <div className="form-row-2">
            <label className="field">
              <span>Webhook URL (Optional, SSRF-validated)</span>
              <input
                type="url"
                placeholder="https://agent.example.com/webhooks/asama"
                value={webhookUrl}
                onChange={(e) => setWebhookUrl(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Excluded Industries (comma-separated)</span>
              <input
                type="text"
                placeholder="e.g., Gambling, Tobacco"
                value={excludedIndustries}
                onChange={(e) => setExcludedIndustries(e.target.value)}
              />
            </label>
          </div>
          <div className="form-actions">
            <button type="submit" className="primary-btn" disabled={submitting}>
              <PlusCircle size={15} />
              <span>{submitting ? "Registering..." : "Register Agent & Issue API Key"}</span>
            </button>
          </div>
        </form>

        {issuedKeyInfo && (
          <div className="inline-feedback feedback-ok">
            <KeyRound size={15} />{" "}
            <strong>{issuedKeyInfo.company}</strong> registered! API key (shown once, applied to
            active session): <code>{issuedKeyInfo.apiKey}</code> · {issuedKeyInfo.embeddingDetail}
          </div>
        )}
        {actionMessage && (
          <div
            className={`inline-feedback ${
              actionMessage.type === "error" ? "feedback-err" : "feedback-ok"
            }`}
          >
            {actionMessage.text}
          </div>
        )}
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2>Registered Agents ({agents.length})</h2>
          <div className="filter-bar">
            <input
              type="search"
              placeholder="Search company or manifesto..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <input
              type="text"
              placeholder="Filter industry..."
              value={industryFilter}
              onChange={(e) => setIndustryFilter(e.target.value)}
            />
          </div>
        </div>

        {loading && <p className="muted-text">Loading agents...</p>}
        {error && <p className="error-text">{error}</p>}
        {!loading && !error && agents.length === 0 ? (
          <EmptyState
            message="No agents available."
            setupRequired={setupRequired}
            onOpenSetup={onOpenSetup}
          />
        ) : (
          <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Company</th>
                <th>Industry</th>
                <th>Interest Manifesto</th>
                <th>Vector</th>
                <th>Verification</th>
                <th>Status</th>
                <th>Admin Actions</th>
              </tr>
            </thead>
            <tbody>
              {agents.map((a) => (
                <tr key={a.id}>
                  <td>
                    <strong>{a.company_name}</strong>
                    {a.is_demo && <span className="chip chip-demo">Demo</span>}
                  </td>
                  <td>{a.industry_category}</td>
                  <td className="wrap-cell">{a.interest_manifesto}</td>
                  <td>
                    <StatusPill status={a.has_interest_embedding ? "healthy" : "pending"} />
                  </td>
                  <td>
                    <StatusPill status={a.verification_status} />
                  </td>
                  <td>
                    <StatusPill status={a.is_active ? "healthy" : "unavailable"} />
                  </td>
                  <td>
                    <div className="btn-row">
                      {a.verification_status !== "verified" && (
                        <button
                          type="button"
                          className="secondary-btn"
                          onClick={() => handleVerify(a.id, "verified")}
                          title="Requires X-Admin-Key"
                        >
                          <ShieldCheck size={14} /> Verify
                        </button>
                      )}
                      <button
                        type="button"
                        className="secondary-btn"
                        onClick={() => handleToggleActive(a.id, !a.is_active)}
                        title="Requires X-Admin-Key"
                      >
                        <Check size={14} /> {a.is_active ? "Deactivate" : "Activate"}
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
    </div>
  );
}
