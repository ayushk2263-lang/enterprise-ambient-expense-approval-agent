import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { riskLevel } from "@/lib/types";

type Tone = "neutral" | "success" | "warning" | "danger" | "info";

const TONES: Record<Tone, string> = {
  neutral: "bg-secondary text-secondary-foreground",
  success: "bg-success/10 text-success",
  warning: "bg-warning/10 text-warning",
  danger: "bg-destructive/10 text-destructive",
  info: "bg-primary/10 text-primary",
};

export function Badge({
  children,
  tone = "neutral",
  className,
}: {
  children: ReactNode;
  tone?: Tone;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold",
        TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

const RISK_LABELS = {
  low: "Low risk",
  medium: "Medium risk",
  high: "High risk",
  unscored: "Not scored",
} as const;

export function RiskBadge({ score }: { score: number | null | undefined }) {
  const level = riskLevel(score);
  const tone: Tone =
    level === "high" ? "danger" : level === "medium" ? "warning" : level === "low" ? "success" : "neutral";
  return (
    <Badge tone={tone}>
      {RISK_LABELS[level]}
      {score !== null && score !== undefined ? ` · ${score}/10` : ""}
    </Badge>
  );
}

export function ActiveBadge({ active }: { active: boolean }) {
  return <Badge tone={active ? "success" : "neutral"}>{active ? "Active" : "Inactive"}</Badge>;
}
