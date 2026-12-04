import { cn } from "@/lib/utils";
import type { ExpenseStatus } from "@/lib/types";

const STYLES: Record<ExpenseStatus, string> = {
  submitted: "bg-secondary text-secondary-foreground",
  processing: "bg-warning/10 text-warning",
  auto_approved: "bg-success/10 text-success",
  pending_approval: "bg-warning/10 text-warning",
  approved: "bg-success/10 text-success",
  rejected: "bg-destructive/10 text-destructive",
  failed: "bg-destructive/10 text-destructive",
  cancelled: "bg-muted text-muted-foreground",
};

const LABELS: Record<ExpenseStatus, string> = {
  submitted: "Submitted",
  processing: "Processing",
  auto_approved: "Auto-approved",
  pending_approval: "Pending approval",
  approved: "Approved",
  rejected: "Rejected",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function StatusBadge({ status }: { status: ExpenseStatus }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold",
        STYLES[status] ?? "bg-secondary text-secondary-foreground",
      )}
    >
      {LABELS[status] ?? status}
    </span>
  );
}
