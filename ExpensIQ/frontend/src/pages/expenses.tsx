import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "react-router-dom";
import { PlusCircle, Search, Receipt, AlertCircle } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { StatusBadge } from "@/components/expenses/status-badge";
import { expenseApi } from "@/lib/api";
import { ApiError } from "@/lib/api-client";
import type { ExpenseStatus } from "@/lib/types";

const STATUS_OPTIONS: { value: "" | ExpenseStatus; label: string }[] = [
  { value: "", label: "All statuses" },
  { value: "submitted", label: "Submitted" },
  { value: "processing", label: "Processing" },
  { value: "pending_approval", label: "Pending approval" },
  { value: "approved", label: "Approved" },
  { value: "auto_approved", label: "Auto-approved" },
  { value: "rejected", label: "Rejected" },
  { value: "cancelled", label: "Cancelled" },
  { value: "failed", label: "Failed" },
];

const PAGE_SIZE = 10;

function formatDate(value: string): string {
  return new Date(value).toLocaleDateString(undefined, { dateStyle: "medium" });
}

export function ExpensesPage() {
  const location = useLocation();
  const created = (location.state as { created?: string } | null)?.created;

  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<"" | ExpenseStatus>("");
  const [page, setPage] = useState(1);

  const expensesQuery = useQuery({
    queryKey: ["expenses", { page, search, status }],
    queryFn: () =>
      expenseApi.list({
        page,
        page_size: PAGE_SIZE,
        q: search || undefined,
        status: status || undefined,
      }),
    placeholderData: keepPreviousData,
  });

  const data = expensesQuery.data;
  const totalPages = data?.total_pages ?? 1;

  return (
    <section className="space-y-6">
      {created ? (
        <div
          role="status"
          className="rounded-lg border border-success/30 bg-success/10 px-4 py-3 text-sm text-success"
        >
          Expense <span className="font-semibold">{created}</span> submitted successfully.
        </div>
      ) : null}

      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Expenses</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {data
              ? `${data.total} expense${data.total === 1 ? "" : "s"} visible to you`
              : "Loading your expense history…"}
          </p>
        </div>
        <Button asChild>
          <Link to="/expenses/new">
            <PlusCircle aria-hidden="true" />
            Submit expense
          </Link>
        </Button>
      </div>

      <form
        className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-card p-4 shadow-card"
        onSubmit={(event) => {
          event.preventDefault();
          setPage(1);
          setSearch(searchInput.trim());
        }}
      >
        <div className="relative min-w-0 flex-1 basis-64">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            placeholder="Search title, merchant or expense number"
            aria-label="Search expenses"
            className="pl-9"
          />
        </div>
        <Select
          value={status}
          aria-label="Filter by status"
          className="w-48"
          onChange={(event) => {
            setStatus(event.target.value as "" | ExpenseStatus);
            setPage(1);
          }}
        >
          {STATUS_OPTIONS.map((option) => (
            <option key={option.value || "all"} value={option.value}>
              {option.label}
            </option>
          ))}
        </Select>
        <Button type="submit" variant="outline">
          Apply
        </Button>
      </form>

      <div className="overflow-hidden rounded-xl border border-border bg-card shadow-card">
        {expensesQuery.isError ? (
          <div className="flex flex-col items-center gap-2 px-6 py-16 text-center">
            <AlertCircle className="h-8 w-8 text-destructive" aria-hidden="true" />
            <p className="text-sm font-medium">Expenses could not be loaded</p>
            <p className="text-sm text-muted-foreground">
              {expensesQuery.error instanceof ApiError
                ? expensesQuery.error.message
                : "Check your connection and try again."}
            </p>
            <Button variant="outline" size="sm" onClick={() => expensesQuery.refetch()}>
              Retry
            </Button>
          </div>
        ) : expensesQuery.isPending ? (
          <div className="space-y-3 p-6" aria-busy="true" aria-label="Loading expenses">
            {Array.from({ length: 5 }).map((_, index) => (
              <div key={index} className="h-10 animate-pulse rounded-md bg-muted" />
            ))}
          </div>
        ) : data && data.items.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-6 py-16 text-center">
            <Receipt className="h-8 w-8 text-muted-foreground" aria-hidden="true" />
            <p className="text-sm font-medium">
              {search || status ? "No expenses match these filters" : "No expenses yet"}
            </p>
            <p className="max-w-sm text-sm text-muted-foreground">
              {search || status
                ? "Try clearing the search or choosing a different status."
                : "Submitted expenses appear here with their approval status."}
            </p>
            {!search && !status ? (
              <Button asChild size="sm" className="mt-2">
                <Link to="/expenses/new">Submit your first expense</Link>
              </Button>
            ) : null}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
                  <th scope="col" className="px-4 py-3 font-medium">Expense</th>
                  <th scope="col" className="px-4 py-3 font-medium">Employee</th>
                  <th scope="col" className="px-4 py-3 font-medium">Department</th>
                  <th scope="col" className="px-4 py-3 font-medium">Category</th>
                  <th scope="col" className="px-4 py-3 text-right font-medium">Amount</th>
                  <th scope="col" className="px-4 py-3 font-medium">Status</th>
                  <th scope="col" className="px-4 py-3 font-medium">Submitted</th>
                  <th scope="col" className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {data?.items.map((expense) => (
                  <tr key={expense.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3">
                      <Link
                        to={`/expenses/${expense.id}`}
                        className="font-medium text-primary hover:underline"
                      >
                        {expense.title}
                      </Link>
                      <p className="text-xs text-muted-foreground">{expense.expense_number}</p>
                    </td>
                    <td className="px-4 py-3">{expense.submitter_name}</td>
                    <td className="px-4 py-3 text-muted-foreground">{expense.department_name}</td>
                    <td className="px-4 py-3 text-muted-foreground">{expense.category_name}</td>
                    <td className="px-4 py-3 text-right font-medium tabular-nums">
                      {expense.currency} {expense.amount}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={expense.status} />
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {formatDate(expense.submitted_at)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Button asChild size="sm" variant="ghost">
                        <Link to={`/expenses/${expense.id}`}>Open</Link>
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {data && data.total > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted-foreground">
            Page {data.page} of {Math.max(totalPages, 1)}
          </p>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1 || expensesQuery.isFetching}
              onClick={() => setPage((current) => Math.max(1, current - 1))}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages || expensesQuery.isFetching}
              onClick={() => setPage((current) => current + 1)}
            >
              Next
            </Button>
          </div>
        </div>
      ) : null}

      <p className="sr-only">Monetary values are shown exactly as stored by the server.</p>
    </section>
  );
}
