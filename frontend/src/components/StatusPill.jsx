const LABEL_MAP = {
  healthy: "Healthy",
  operational: "Operational",
  connected: "Connected",
  configured: "Configured",
  verified: "Verified",
  approved: "Approved",
  selected: "Selected",
  delivered: "Delivered",
  succeeded: "Succeeded",
  acknowledged: "Engaged",
  engaged: "Engaged",
  published: "Published",
  degraded: "Degraded",
  unconfigured: "Not Configured",
  setup: "Setup Required",
  pending: "Pending",
  ignored: "Ignored",
  unavailable: "Unavailable",
  disconnected: "Disconnected",
  failed: "Failed",
  rejected: "Rejected",
  rejected_metadata: "Filtered (Stage 1)",
  rejected_similarity: "Low Similarity",
  rejected_threshold: "Below Threshold",
  rejected_cap: "Capped (Top 5)",
  blocked_ssrf: "Blocked (SSRF)",
  circuit_open: "Circuit Open",
  timeout: "Timeout",
};

export function StatusPill({ status }) {
  const normalized = (status || "unknown").toLowerCase();
  const variant = [
    "healthy",
    "operational",
    "connected",
    "configured",
    "verified",
    "approved",
    "selected",
    "delivered",
    "succeeded",
    "acknowledged",
    "engaged",
    "published",
  ].includes(normalized)
    ? "healthy"
    : ["degraded", "unconfigured", "setup", "pending", "ignored", "rejected_threshold", "rejected_cap"].includes(
        normalized
      )
    ? "warning"
    : "error";

  return (
    <span className={`status-pill pill-${variant}`}>
      <span className="status-dot" />
      {LABEL_MAP[normalized] || status}
    </span>
  );
}
