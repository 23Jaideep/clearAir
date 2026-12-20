import type { ReactNode } from "react";
import { categoryTone, type Tone } from "../format";
import type { ConfidenceLabel } from "../types";

/** Status icons: shape differs per level so meaning never rests on color alone. */
function StatusIcon({ tone }: { tone: Tone }) {
  const common = { width: 14, height: 14, viewBox: "0 0 16 16", "aria-hidden": true } as const;
  switch (tone) {
    case "good":
      return (
        <svg {...common}><circle cx="8" cy="8" r="7" className="icon-fill" /><path d="M4.8 8.2l2.1 2.1 4.3-4.6" className="icon-mark" /></svg>
      );
    case "warning":
      return (
        <svg {...common}><path d="M8 1.5l7 12.5H1z" className="icon-fill" /><path d="M8 6v3.6M8 11.6v.1" className="icon-mark" /></svg>
      );
    case "serious":
      return (
        <svg {...common}><rect x="1.5" y="1.5" width="13" height="13" rx="2" className="icon-fill" /><path d="M8 4.5v4.4M8 11.2v.1" className="icon-mark" /></svg>
      );
    case "critical":
      return (
        <svg {...common}><path d="M5.1 1h5.8L15 5.1v5.8L10.9 15H5.1L1 10.9V5.1z" className="icon-fill" /><path d="M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8" className="icon-mark" /></svg>
      );
    default:
      return (
        <svg {...common}><circle cx="8" cy="8" r="6.5" className="icon-ring" /><path d="M6.3 6.2a1.8 1.8 0 113 1.4c-.7.4-1.3.8-1.3 1.7M8 11.4v.1" className="icon-mark-ink" /></svg>
      );
  }
}

export function CategoryBadge({ category, standard = "naqi", size = "md" }: {
  category: string | null | undefined; standard?: "naqi" | "us_epa"; size?: "sm" | "md";
}) {
  const tone = categoryTone(category, standard);
  return (
    <span className={`status status--${tone} status--${size}`}>
      <StatusIcon tone={tone} />
      <span>{category ?? "Unknown"}</span>
    </span>
  );
}

const CONF_STEPS: Record<ConfidenceLabel, number> = { High: 3, Medium: 2, Low: 1, None: 0 };

/** Confidence is ordinal evidence strength, not good/bad state: one ink, filled pips. */
export function ConfidenceBadge({ label, value }: { label: ConfidenceLabel; value?: number }) {
  const n = CONF_STEPS[label];
  const title = value !== undefined ? `${label} confidence (${value.toFixed(2)} of 1)` : `${label} confidence`;
  return (
    <span className="confidence" title={title} aria-label={title}>
      <span className="pips" aria-hidden="true">
        {[0, 1, 2].map((i) => <span key={i} className={i < n ? "pip pip--on" : "pip"} />)}
      </span>
      <span>{label === "None" ? "No data" : `${label} confidence`}</span>
    </span>
  );
}

export function Chip({ children, kind = "neutral", title }: { children: ReactNode; kind?: "neutral" | "accent" | "outline"; title?: string }) {
  return <span className={`chip chip--${kind}`} title={title}>{children}</span>;
}
