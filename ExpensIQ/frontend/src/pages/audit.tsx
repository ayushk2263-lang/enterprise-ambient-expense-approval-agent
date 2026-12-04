import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, Input, Label, Select } from "@/components/ui/field";
import {
  EmptyState,
  ErrorState,
  LoadingRows,
  PageHeader,
  Pagination,
} from "@/components/ui/states";
import { auditApi } from "@/lib/api";
import { formatDateTime, humanise } from "@/lib/format";

const PAGE_SIZE = 20;

const ACTION_GROUPS = [
  { value: "", label: "All actions" },
  { value: "expense.create", label: "Expense created" },
  { value: "expense.update", label: "Expense updated" },
  { value: "expense.cancel", label: "Expense cancelled" },
  { value: "expense.processed", label: "Expense processed" },
  { value: "expense.policy_blocked", label: "Policy blocked" },
  { value: "expense.auto_approved", label: "Auto approved" },
  { value: "approval.approve", label: "Approval approved" },
  { value: "approval.reject", label: "Approval rejected" },
  { value: "receipt.upload", label: "Receipt uploaded" },
  { value: "receipt.quarantined", label: "Receipt quarantined" },
  { value: "auth.login_succeeded", label: "Sign-in succeeded" },
  { value: "auth.login_failed", label: "Sign-in failed" },
  { value: "user.roles_changed", label: "Roles changed" },
  { value: "policy.update", label: "Policy updated" },
  { value: "settings.update", label: "Settings updated" },
];

const ENTITY_TYPES = [
  { value: "", label: "All resources" },
  { value: "expense", label: "Expense" },
  { value: "approval_request", label: "Approval request" },
  { value: "receipt", label: "Receipt" },
  { value: "policy", label: "Policy" },
  { value: "user", label: "User" },
  { value: "organization_settings", label: "Organization settings" },
  { value: "agent_run", label: "Agent run" },
];

export function AuditPage() {
  const [action, setAction] = useState("");
  const [entityType, setEntityType] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);

  const logs = useQuery({
    queryKey: ["audit", { action, entityType, dateFrom, dateTo, page }],
    queryFn: () =>
      auditApi.list({
        page,
        page_size: PAGE_SIZE,
        action: action || undefined,
        entity_type: entityType || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      }),
    placeholderData: keepPreviousData,
  });

  const data = logs.data;

  return (
    <section className="space-y-6">
      <PageHeader
        title="Audit logs"
        description="Append-only history of consequential actions. Records cannot be edited or deleted here."
      />

      <Card className="p-0">
        <div className="grid gap-3 border-b border-border p-4 sm:grid-cols-2 lg:grid-cols-5">
          <div className="space-y-1.5">
            <Label htmlFor="audit-action">Action</Label>
            <Select
              id="audit-action"
              value={action}
              onChange={(event) => {
                setAction(event.target.value);
                setPage(1);
              }}
            >
              {ACTION_GROUPS.map((option) => (
                <option key={option.value || "all"} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="audit-entity">Resource</Label>
            <Select
              id="audit-entity"
              value={entityType}
              onChange={(event) => {
                setEntityType(event.target.value);
                setPage(1);
              }}
            >
              {ENTITY_TYPES.map((option) => (
                <option key={option.value || "all"} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="audit-from">From</Label>
            <Input
              id="audit-from"
              type="date"
              value={dateFrom}
              onChange={(event) => {
                setDateFrom(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="audit-to">To</Label>
            <Input
              id="audit-to"
              type="date"
              value={dateTo}
              onChange={(event) => {
                setDateTo(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <div className="flex items-end">
            <Button
              variant="ghost"
              onClick={() => {
                setAction("");
                setEntityType("");
                setDateFrom("");
                setDateTo("");
                setPage(1);
              }}
            >
              Clear
            </Button>
          </div>
        </div>

        {logs.isError ? (
          <ErrorState
            title="Audit history could not be loaded"
            error={logs.error}
            onRetry={() => logs.refetch()}
          />
        ) : logs.isPending ? (
          <LoadingRows />
        ) : data && data.items.length === 0 ? (
          <EmptyState
            title="No audit records match"
            description="Try a different action, resource or date range."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
                  <th scope="col" className="px-4 py-3 font-medium">When</th>
                  <th scope="col" className="px-4 py-3 font-medium">Actor</th>
                  <th scope="col" className="px-4 py-3 font-medium">Action</th>
                  <th scope="col" className="px-4 py-3 font-medium">Resource</th>
                  <th scope="col" className="px-4 py-3 font-medium">Details</th>
                </tr>
              </thead>
              <tbody>
                {data?.items.map((entry) => (
                  <tr key={entry.id} className="border-b border-border align-top last:border-0">
                    <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">
                      {formatDateTime(entry.created_at)}
                    </td>
                    <td className="px-4 py-3">
                      <p>{entry.actor_role ? humanise(entry.actor_role) : "System"}</p>
                      {entry.ip ? (
                        <p className="text-xs text-muted-foreground">{entry.ip}</p>
                      ) : null}
                    </td>
                    <td className="px-4 py-3">
                      <Badge>{entry.action}</Badge>
                    </td>
                    <td className="px-4 py-3">
                      <p>{humanise(entry.entity_type)}</p>
                      {entry.entity_id ? (
                        <p className="font-mono text-xs text-muted-foreground">
                          {entry.entity_id.slice(0, 8)}…
                        </p>
                      ) : null}
                    </td>
                    <td className="px-4 py-3">
                      {entry.before || entry.after ? (
                        <details className="max-w-md">
                          <summary className="cursor-pointer text-xs font-medium text-primary">
                            View metadata
                          </summary>
                          <pre className="mt-2 max-h-56 overflow-auto rounded bg-muted p-2 text-xs">
                            {JSON.stringify({ before: entry.before, after: entry.after }, null, 2)}
                          </pre>
                        </details>
                      ) : (
                        <span className="text-xs text-muted-foreground">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {data ? (
        <Pagination
          page={data.page}
          totalPages={data.total_pages}
          total={data.total}
          isFetching={logs.isFetching}
          onChange={setPage}
          noun="audit record"
        />
      ) : null}
    </section>
  );
}
