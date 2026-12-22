interface ErrorStateProps {
  message: string;
  onRetry?: () => void;
}

/** Honest error surface; never hides a failed request behind fake content. */
export function ErrorState({ message, onRetry }: ErrorStateProps) {
  return (
    <div className="state state-error" role="alert">
      <span className="state-title">Request failed</span>
      <span>{message}</span>
      {onRetry && (
        <button type="button" className="btn" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}
