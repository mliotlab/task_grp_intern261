export type StatusTone = "neutral" | "progress" | "success" | "danger";

interface StatusBadgeProps {
  tone: StatusTone;
  label: string;
}

/** Small pill with a coloured dot; the text label carries the meaning, not the colour alone. */
export function StatusBadge({ tone, label }: StatusBadgeProps) {
  return (
    <span className={`status-badge status-${tone}`}>
      <span className="status-badge-dot" aria-hidden="true" />
      {label}
    </span>
  );
}
