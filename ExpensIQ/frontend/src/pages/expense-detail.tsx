import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Clock, FileText } from "lucide-react";

import { Badge, RiskBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/field";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { StatusBadge } from "@/components/expenses/status-badge";
import { useAuth } from "@/hooks/use-auth";
import { approvalApi, expenseApi } from "@/lib/api";
import { env } from "@/lib/env";
import { formatDate, formatDateTime, formatMoney, humanise } from "@/lib/format";

export function ExpenseDetailPage() {
  const { expenseId = "" } = useParams();
  const { user } = useAuth();

  const expense = useQuery({
    queryKey: ["expenses", "detail", expenseId],
    queryFn: () => expenseApi.get(expenseId),
    enabled: Boolean(expenseId),
  });

  const timeline = useQuery({
    queryKey: ["expenses", "timeline", expenseId],
    queryFn: () => expenseApi.timeline(expenseId),
    enabled: Boolean(expenseId),
  });

  const riskFlags = useQuery({
    queryKey: ["expenses", "risk-flags", expenseId],
    queryFn: () => expenseApi.riskFlags(expenseId),
    enabled: Boolean(expenseId),
  });

  const approval = useQuery({
    queryKey: ["approvals", "for-expense", expense.data?.current_approval_request_id],
    queryFn: () => approvalApi.get(expense.data!.current_approval_request_id!),
    enabled: Boolean(expense.data?.current_approval_request_id),
    retry: false,
  });

  if (expense.isPending) {
    return (
      <Card>
        <LoadingRows />
      </Card>
    );
  }

  if (expense.isError) {
    return (
      <Card>
        <ErrorState
          title="Expense unavailable"
          error={expense.error}
          onRetry={() => expense.refetch()}
        />
      </Card>
    );
  }

  const data = expense.data;
  if (!data) {
    return (
      <Card>
        <EmptyState title="Expense not found" />
      </Card>
    );
  }

  const isOwner = user?.id === data.submitter.id;

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Button asChild variant="ghost" size="sm">
          <Link to="/expenses">
            <ArrowLeft aria-hidden="true" />
            Back to expenses
          </Link>
        </Button>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={data.status} />
          {data.risk ? <RiskBadge score={data.risk.score} /> : null}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold tracking-tight">{data.title}</h2>
                <p className="mt-1 text-sm text-muted-foreground">{data.expense_number}</p>
              </div>
              <div className="text-right">
                <p className="text-2xl font-semibold tabular-nums">
                  {formatMoney(data.amount, data.currency)}
                </p>
                <p className="text-xs text-muted-foreground">Incurred {formatDate(data.incurred_on)}</p>
              </div>
            </div>

            <dl className="mt-6 grid gap-4 border-t border-border pt-4 sm:grid-cols-2">
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Category</dt>
                <dd className="mt-1 text-sm">{data.category.name}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Merchant</dt>
                <dd className="mt-1 text-sm">{data.merchant ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Payment method</dt>
                <dd className="mt-1 text-sm">{data.payment_method ? humanise(data.payment_method) : "—"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Submitted</dt>
                <dd className="mt-1 text-sm">{formatDateTime(data.submitted_at)}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Origin</dt>
                <dd className="mt-1 text-sm">{humanise(data.source)}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Decided</dt>
                <dd className="mt-1 text-sm">{formatDateTime(data.decided_at)}</dd>
              </div>
            </dl>

            <div className="mt-5 border-t border-border pt-4">
              <h3 className="text-sm font-semibold">Description</h3>
              <p className="mt-2 whitespace-pre-line text-sm text-muted-foreground">{data.description}</p>
              {data.business_purpose ? (
                <>
                  <h3 className="mt-4 text-sm font-semibold">Business purpose</h3>
                  <p className="mt-2 text-sm text-muted-foreground">{data.business_purpose}</p>
                </>
              ) : null}
            </div>
          </Card>

          {data.risk ? (
            <Card>
              <h3 className="text-sm font-semibold">AI assessment</h3>
              <div className="mt-3 space-y-3">
                <RiskBadge score={data.risk.score} />
                <p className="text-sm text-muted-foreground">
                  {data.risk.summary || "No summary was produced."}
                </p>
                {data.risk.factors.length > 0 ? (
                  <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
                    {data.risk.factors.map((factor) => (
                      <li key={factor}>{factor}</li>
                    ))}
                  </ul>
                ) : null}
                {data.risk.security_alert ? (
                  <Badge tone="danger">A prompt-injection attempt was detected</Badge>
                ) : null}
                <p className="text-xs text-muted-foreground">
                  AI risk informs the reviewer. It never changes the approval outcome on its own.
                </p>
              </div>
            </Card>
          ) : null}

          <Card>
            <h3 className="text-sm font-semibold">Receipts</h3>
            {data.receipts.length === 0 ? (
              <p className="mt-2 text-sm text-muted-foreground">
                No receipt attached.
                {isOwner && (data.status === "submitted" || data.status === "failed")
                  ? " Add one from the expense list while the expense is still editable."
                  : ""}
              </p>
            ) : (
              <ul className="mt-3 space-y-2">
                {data.receipts.map((receipt) => (
                  <li key={receipt.id}>
                    <a
                      href={`${env.apiBaseUrl}/receipts/${receipt.id}/content`}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-2 rounded-md border border-border px-3 py-2 text-sm text-primary hover:bg-accent"
                    >
                      <FileText className="h-4 w-4" aria-hidden="true" />
                      <span className="truncate">{receipt.original_filename}</span>
                      <span className="ml-auto text-xs text-muted-foreground">
                        {humanise(receipt.scan_status)}
                      </span>
                    </a>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card>
            <h3 className="text-sm font-semibold">Approval stage</h3>
            {approval.data ? (
              <dl className="mt-3 space-y-3 text-sm">
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Status</dt>
                  <dd className="capitalize">{approval.data.status}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Reviewer</dt>
                  <dd>{approval.data.assigned_to?.full_name ?? "Unassigned"}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Reason</dt>
                  <dd className="text-right">{humanise(approval.data.routing_reason)}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">Due</dt>
                  <dd>{formatDateTime(approval.data.due_at)}</dd>
                </div>
              </dl>
            ) : data.status === "pending_approval" ? (
              <p className="mt-2 flex items-center gap-2 text-sm text-muted-foreground">
                <Clock className="h-4 w-4" aria-hidden="true" />
                Awaiting assignment details.
              </p>
            ) : (
              <p className="mt-2 text-sm text-muted-foreground">
                No open approval stage for this expense.
              </p>
            )}
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Risk flags</h3>
            {riskFlags.isPending ? (
              <p className="mt-2 text-sm text-muted-foreground">Loading…</p>
            ) : riskFlags.isError ? (
              <p className="mt-2 text-sm text-muted-foreground">Risk flags unavailable.</p>
            ) : riskFlags.data && riskFlags.data.length > 0 ? (
              <ul className="mt-3 space-y-2">
                {riskFlags.data.map((flag) => (
                  <li key={flag.id} className="rounded-md border border-border p-2 text-sm">
                    <p className="font-medium">{flag.flag_type.replace(/_/g, " ")}</p>
                    <p className="text-xs text-muted-foreground">{flag.reason}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-sm text-muted-foreground">No risk flags.</p>
            )}
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Timeline</h3>
            {timeline.isPending ? (
              <p className="mt-2 text-sm text-muted-foreground">Loading…</p>
            ) : timeline.isError ? (
              <p className="mt-2 text-sm text-muted-foreground">Timeline is unavailable.</p>
            ) : timeline.data && timeline.data.length > 0 ? (
              <ol className="mt-3 space-y-3">
                {timeline.data.map((entry, index) => (
                  <li key={`${entry.at}-${index}`} className="border-l-2 border-border pl-3">
                    <p className="text-sm font-medium">{humanise(entry.summary)}</p>
                    <p className="text-xs text-muted-foreground">
                      {formatDateTime(entry.at)}
                      {entry.actor ? ` · ${entry.actor}` : ""}
                    </p>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="mt-2 text-sm text-muted-foreground">No timeline events yet.</p>
            )}
          </Card>
        </div>
      </div>
    </section>
  );
}
