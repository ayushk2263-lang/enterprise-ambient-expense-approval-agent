import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Check, FileText, ShieldAlert, X } from "lucide-react";

import { Badge, RiskBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, FieldError, Label, Textarea } from "@/components/ui/field";
import { ConfirmDialog } from "@/components/ui/dialog";
import {
  EmptyState,
  ErrorState,
  InlineError,
  LoadingRows,
} from "@/components/ui/states";
import { StatusBadge } from "@/components/expenses/status-badge";
import { useAuth } from "@/hooks/use-auth";
import { approvalApi, policyApi } from "@/lib/api";
import { env } from "@/lib/env";
import { formatDate, formatDateTime, formatMoney, humanise } from "@/lib/format";
import type { ApprovalRequest } from "@/lib/types";
import { ApiError } from "@/lib/api-client";

function ReceiptPreview({ receipt }: { receipt: ApprovalRequest["expense"]["receipts"][number] }) {
  const url = `${env.apiBaseUrl}/receipts/${receipt.id}/content`;
  if (receipt.content_type === "application/pdf") {
    return (
      <a
        href={url}
        target="_blank"
        rel="noreferrer"
        className="flex items-center gap-2 rounded-md border border-border px-3 py-2 text-sm text-primary hover:bg-accent"
      >
        <FileText className="h-4 w-4" aria-hidden="true" />
        {receipt.original_filename}
      </a>
    );
  }
  return (
    <a href={url} target="_blank" rel="noreferrer" className="block">
      <img
        src={url}
        alt={`Receipt ${receipt.original_filename}`}
        className="max-h-64 w-full rounded-md border border-border object-contain"
        loading="lazy"
      />
      <span className="mt-1 block truncate text-xs text-muted-foreground">
        {receipt.original_filename}
      </span>
    </a>
  );
}

export function ApprovalDetailPage() {
  const { requestId = "" } = useParams();
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [dialog, setDialog] = useState<"approve" | "reject" | null>(null);
  const [comment, setComment] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const request = useQuery({
    queryKey: ["approvals", "detail", requestId],
    queryFn: () => approvalApi.get(requestId),
    enabled: Boolean(requestId),
  });

  const expense = request.data?.expense;

  const policy = useQuery({
    queryKey: ["policies", "evaluate", expense?.id, expense?.version],
    queryFn: () =>
      policyApi.evaluate({
        amount: expense!.amount,
        currency: expense!.currency,
        category_id: expense!.category.id,
        department_id: expense!.department.id,
        has_receipt: (expense!.receipts?.length ?? 0) > 0,
        risk_score: expense!.risk?.score,
      }),
    enabled: Boolean(expense),
    retry: false,
  });

  const invalidate = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["approvals"] }),
      queryClient.invalidateQueries({ queryKey: ["expenses"] }),
      queryClient.invalidateQueries({ queryKey: ["analytics"] }),
      queryClient.invalidateQueries({ queryKey: ["notifications"] }),
    ]);
  };

  const decide = useMutation({
    mutationFn: async (action: "approve" | "reject") => {
      if (!request.data) throw new Error("Approval request is not loaded");
      const body = {
        comment: comment.trim() || undefined,
        expected_version: request.data.expense.version,
      };
      if (action === "approve") return approvalApi.approve(request.data.id, body);
      return approvalApi.reject(request.data.id, { comment: comment.trim(), expected_version: body.expected_version });
    },
    onSuccess: async (updated) => {
      setDialog(null);
      setComment("");
      setFormError(null);
      setSuccess(
        updated.status === "approved"
          ? "Decision recorded: expense approved."
          : "Decision recorded: expense rejected.",
      );
      await invalidate();
    },
    onError: (error) => {
      setFormError(
        error instanceof ApiError
          ? error.code === "STALE_VERSION"
            ? "This expense changed since you opened it. Reload the review before deciding."
            : error.message
          : "The decision could not be recorded. Try again.",
      );
    },
  });

  if (request.isPending) {
    return (
      <Card>
        <LoadingRows />
      </Card>
    );
  }

  if (request.isError) {
    return (
      <Card>
        <ErrorState
          title="Approval request unavailable"
          error={request.error}
          onRetry={() => request.refetch()}
        />
      </Card>
    );
  }

  const data = request.data;
  if (!data || !expense) {
    return (
      <Card>
        <EmptyState title="Approval request not found" />
      </Card>
    );
  }

  const isSubmitter = user?.id === expense.submitter.id;
  const rejectNeedsReason = dialog === "reject" && comment.trim().length === 0;

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Button asChild variant="ghost" size="sm">
          <Link to="/approvals">
            <ArrowLeft aria-hidden="true" />
            Back to approvals
          </Link>
        </Button>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={expense.status} />
          <Badge tone="info">{humanise(data.routing_reason)}</Badge>
          <RiskBadge score={expense.risk?.score} />
        </div>
      </div>

      {success ? (
        <div
          role="status"
          className="rounded-lg border border-success/30 bg-success/10 px-4 py-3 text-sm text-success"
        >
          {success}
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Card>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold tracking-tight">{expense.title}</h2>
                <p className="mt-1 text-sm text-muted-foreground">{expense.expense_number}</p>
              </div>
              <div className="text-right">
                <p className="text-2xl font-semibold tabular-nums">
                  {formatMoney(expense.amount, expense.currency)}
                </p>
                <p className="text-xs text-muted-foreground">Incurred {formatDate(expense.incurred_on)}</p>
              </div>
            </div>

            <dl className="mt-6 grid gap-4 border-t border-border pt-4 sm:grid-cols-2">
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Employee</dt>
                <dd className="mt-1 text-sm">{expense.submitter.full_name}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Department</dt>
                <dd className="mt-1 text-sm">{expense.department.name}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Category</dt>
                <dd className="mt-1 text-sm">{expense.category.name}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Merchant</dt>
                <dd className="mt-1 text-sm">{expense.merchant ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Payment method</dt>
                <dd className="mt-1 text-sm">{expense.payment_method ? humanise(expense.payment_method) : "—"}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Submitted</dt>
                <dd className="mt-1 text-sm">{formatDateTime(expense.submitted_at)}</dd>
              </div>
            </dl>

            <div className="mt-5 border-t border-border pt-4">
              <h3 className="text-sm font-semibold">Description</h3>
              <p className="mt-2 whitespace-pre-line text-sm text-muted-foreground">{expense.description}</p>
              {expense.business_purpose ? (
                <>
                  <h3 className="mt-4 text-sm font-semibold">Business purpose</h3>
                  <p className="mt-2 text-sm text-muted-foreground">{expense.business_purpose}</p>
                </>
              ) : null}
            </div>
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">AI risk assessment</h3>
            {expense.risk ? (
              <div className="mt-3 space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <RiskBadge score={expense.risk.score} />
                  {expense.risk.security_alert ? (
                    <Badge tone="danger">
                      <ShieldAlert className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                      Injection attempt flagged
                    </Badge>
                  ) : null}
                </div>
                <p className="text-sm text-muted-foreground">
                  {expense.risk.summary || "The agent did not provide a summary."}
                </p>
                {expense.risk.factors.length > 0 ? (
                  <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
                    {expense.risk.factors.map((factor) => (
                      <li key={factor}>{factor}</li>
                    ))}
                  </ul>
                ) : null}
                {expense.risk.redacted_categories.length > 0 ? (
                  <p className="text-xs text-muted-foreground">
                    Redacted before model review: {expense.risk.redacted_categories.join(", ")}
                  </p>
                ) : null}
                <p className="text-xs text-muted-foreground">
                  Advisory only. The agent cannot approve or reject an expense.
                </p>
              </div>
            ) : (
              <p className="mt-2 text-sm text-muted-foreground">
                No AI assessment is recorded for this expense. Routing fell back to deterministic
                policy, which never blocks a human decision.
              </p>
            )}
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Policy evaluation</h3>
            {policy.isPending ? (
              <p className="mt-2 text-sm text-muted-foreground">Evaluating…</p>
            ) : policy.isError ? (
              <p className="mt-2 text-sm text-muted-foreground">
                Policy evaluation is unavailable for this request.
              </p>
            ) : policy.data ? (
              <div className="mt-3 space-y-3">
                <Badge
                  tone={
                    policy.data.decision === "blocked"
                      ? "danger"
                      : policy.data.decision === "auto_approve"
                        ? "success"
                        : "warning"
                  }
                >
                  {humanise(policy.data.decision)}
                </Badge>
                {policy.data.matched_rules.length > 0 ? (
                  <ul className="space-y-1 text-sm text-muted-foreground">
                    {policy.data.matched_rules.map((rule, index) => (
                      <li key={`${rule.policy_code}-${index}`}>
                        <span className="font-medium">{rule.policy_code}</span> — {rule.reason}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No policy rule produced a finding. The expense requires a human decision because
                    no policy grants automated approval.
                  </p>
                )}
                <p className="text-xs text-muted-foreground">
                  Required approver: {humanise(policy.data.required_approver_role)}
                </p>
              </div>
            ) : null}
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Receipts</h3>
            {expense.receipts.length === 0 ? (
              <p className="mt-2 text-sm text-muted-foreground">No receipt was attached.</p>
            ) : (
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                {expense.receipts.map((receipt) => (
                  <ReceiptPreview key={receipt.id} receipt={receipt} />
                ))}
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card>
            <h3 className="text-sm font-semibold">Decision</h3>
            {data.status !== "pending" ? (
              <div className="mt-3 space-y-2 text-sm text-muted-foreground">
                <Badge tone={data.status === "approved" ? "success" : "danger"}>{data.status}</Badge>
                <p>Resolved {formatDateTime(data.resolved_at)}.</p>
              </div>
            ) : isSubmitter ? (
              <p className="mt-3 text-sm text-muted-foreground">
                You submitted this expense, so you cannot decide it. Another manager or a finance
                admin must review it.
              </p>
            ) : (
              <div className="mt-4 space-y-3">
                <Button
                  className="w-full"
                  disabled={decide.isPending}
                  onClick={() => {
                    setComment("");
                    setFormError(null);
                    setDialog("approve");
                  }}
                >
                  <Check aria-hidden="true" />
                  Approve expense
                </Button>
                <Button
                  variant="destructive"
                  className="w-full"
                  disabled={decide.isPending}
                  onClick={() => {
                    setComment("");
                    setFormError(null);
                    setDialog("reject");
                  }}
                >
                  <X aria-hidden="true" />
                  Reject expense
                </Button>
                <p className="text-xs text-muted-foreground">
                  The decision is final once recorded and is written to the audit trail.
                </p>
              </div>
            )}

            <dl className="mt-6 space-y-3 border-t border-border pt-4 text-sm">
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">Assigned to</dt>
                <dd>{data.assigned_to?.full_name ?? "Unassigned"}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">Requested</dt>
                <dd>{formatDateTime(data.requested_at)}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">Due</dt>
                <dd>{formatDateTime(data.due_at)}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">Agent run</dt>
                <dd>{data.agent_run ? humanise(data.agent_run.status) : "None"}</dd>
              </div>
            </dl>
          </Card>

          <Card>
            <h3 className="text-sm font-semibold">Approval history</h3>
            {data.actions.length === 0 ? (
              <p className="mt-2 text-sm text-muted-foreground">No actions recorded yet.</p>
            ) : (
              <ol className="mt-3 space-y-3">
                {data.actions.map((action) => (
                  <li key={action.id} className="border-l-2 border-border pl-3">
                    <p className="text-sm font-medium">
                      {humanise(action.action)} · {action.actor?.full_name ?? "System"}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {formatDateTime(action.created_at)} · {action.previous_status} → {action.new_status}
                    </p>
                    {action.comment ? (
                      <p className="mt-1 whitespace-pre-line text-sm text-muted-foreground">
                        {action.comment}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </div>
      </div>

      <ConfirmDialog
        open={dialog !== null}
        title={dialog === "reject" ? "Reject this expense" : "Approve this expense"}
        description={
          dialog === "reject"
            ? "The employee sees your reason. A rejection reason is required."
            : "Approval is recorded immediately and cannot be undone."
        }
        confirmLabel={dialog === "reject" ? "Reject expense" : "Approve expense"}
        confirmVariant={dialog === "reject" ? "destructive" : "default"}
        busy={decide.isPending}
        confirmDisabled={rejectNeedsReason}
        onConfirm={() => dialog && decide.mutate(dialog)}
        onClose={() => {
          if (decide.isPending) return;
          setDialog(null);
          setComment("");
          setFormError(null);
        }}
      >
        {formError ? <InlineError>{formError}</InlineError> : null}
        <div className="space-y-1.5">
          <Label htmlFor="decision-comment">
            {dialog === "reject" ? "Rejection reason (required)" : "Comment (optional)"}
          </Label>
          <Textarea
            id="decision-comment"
            value={comment}
            maxLength={2000}
            onChange={(event) => setComment(event.target.value)}
            placeholder={
              dialog === "reject"
                ? "Explain what the employee needs to correct"
                : "Add context for the audit trail"
            }
          />
          {rejectNeedsReason ? <FieldError>A rejection reason is required.</FieldError> : null}
        </div>
        <p className="text-xs text-muted-foreground">
          Expense version {expense.version}. If it changes before you submit, the server rejects the
          decision and asks you to reload.
        </p>
      </ConfirmDialog>
    </section>
  );
}
