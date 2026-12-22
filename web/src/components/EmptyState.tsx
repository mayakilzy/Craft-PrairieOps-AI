interface UpcomingFeature {
  phase: string;
  title: string;
  description: string;
}

interface EmptyStateProps {
  title: string;
  description: string;
  upcoming: UpcomingFeature[];
}

/** Explains what a not-yet-built feature will do and when it arrives. */
export function EmptyState({ title, description, upcoming }: EmptyStateProps) {
  return (
    <section className="empty-state" aria-labelledby="empty-title">
      <h2 id="empty-title">{title}</h2>
      <p>{description}</p>
      <ul className="upcoming-list">
        {upcoming.map((item) => (
          <li key={item.phase + item.title}>
            <span className="phase-tag">{item.phase}</span>
            <span className="upcoming-title">{item.title}</span>
            <span className="upcoming-desc">{item.description}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
