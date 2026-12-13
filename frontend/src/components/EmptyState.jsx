export function EmptyState({ message, setupRequired = false, onOpenSetup }) {
  return (
    <div className="empty-state">
      <span className="muted-text">{message}</span>
      {setupRequired &&
        (onOpenSetup ? (
          <button
            type="button"
            className="setup-indicator"
            onClick={onOpenSetup}
            title="Open System & Setup"
          >
            Setup required
          </button>
        ) : (
          <span className="setup-indicator">Setup required</span>
        ))}
    </div>
  );
}
