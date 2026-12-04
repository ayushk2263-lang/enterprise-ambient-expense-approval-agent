import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Search } from "lucide-react";

import { Badge, RiskBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, Input, Label, Select } from "@/components/ui/field";
import {
  EmptyState,
  ErrorState,
  LoadingRows,
  PageHeader,
  Pagination,
} from "@/components/ui/states";
import { StatusBadge } from "@/components/expenses/status-badge";
import { analyticsApi, approvalApi, categoryApi, peopleApi, type ApprovalQuery } from "@/lib/api";
import { formatDateTime, formatMoney, humanise } from "@/lib/format";
import type { ApprovalRequestStatus } from "@/lib/types";

const PAGE_SIZE = 10;

const STATUS_OPTIONS: { value: ApprovalRequestStatus | ""; label: string }[] = [
  { value: "pending", label: "Pending" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "cancelled", label: "Cancelled" },
  { value: "expired", label: "Expired" },
  { value: "", label: "All statuses" },
];

const SORT_OPTIONS = [
  { value: "-requested_at", label: "Newest first" },
  { value: "requested_at", label: "Oldest first" },
  { value: "due_at", label: "Due soonest" },
  { value: "-amount", label: "Largest amount" },
  { value: "amount", label: "Smallest amount" },
];

export function ApprovalsPage() {
  const [status, setStatus] = useState<ApprovalRequestStatus | "">("pending");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [sort, setSort] = useState("-requested_at");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [minAmount, setMinAmount] = useState("");
  const [maxAmount, setMaxAmount] = useState("");
  const [page, setPage] = useState(1);

  const categories = useQuery({ queryKey: ["categories"], queryFn: categoryApi.list, staleTime: 300_000 });
  const departments = useQuery({
    queryKey: ["departments"],
    queryFn: () => peopleApi.departments(),
    staleTime: 300_000,
  });

  const query: ApprovalQuery = {
    page,
    page_size: PAGE_SIZE,
    status: status || undefined,
    q: search || undefined,
    sort,
  };
  const extended = {
    category_id: categoryId || undefined,
    department_id: departmentId || undefined,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
    min_amount: minAmount || undefined,
    max_amount: maxAmount || undefined,
  };

  const queue = useQuery({
    queryKey: ["approvals", "queue", { query, extended }],
    queryFn: () => approvalApi.list({ ...query, ...extended }),
    placeholderData: keepPreviousData,
  });

  const breakdown = useQuery({
    queryKey: ["analytics", "breakdown", "approvals"],
    queryFn: () => analyticsApi.breakdown(),
  });

  const data = queue.data;
  const riskCounts = breakdown.data?.risk_distribution ?? [];
  const pendingTotal = breakdown.data?.turnaround.pending_past_due ?? 0;

  const resetFilters = () => {
    setSearchInput("");
    setSearch("");
    setCategoryId("");
    setDepartmentId("");
    setDateFrom("");
    setDateTo("");
    setMinAmount("");
    setMaxAmount("");
    setSort("-requested_at");
    setStatus("pending");
    setPage(1);
  };

  return (
    <section className="space-y-6">
      <PageHeader
        title="Approvals"
        description="Review expenses routed to you. Every decision is enforced and audited by the server."
        actions={
          <Button asChild variant="outline">
            <Link to="/analytics">View analytics</Link>
          </Button>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-5">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Pending in your scope
          </p>
          <p className="mt-2 text-2xl font-semibold tabular-nums">
            {breakdown.isPending ? "…" : (breakdown.data?.status_counts.pending_approval ?? 0)}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">Expenses awaiting a human decision</p>
        </Card>
        <Card className="p-5">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Approved
          </p>
          <p className="mt-2 text-2xl font-semibold tabular-nums">
            {breakdown.isPending ? "…" : (breakdown.data?.status_counts.approved ?? 0)}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">Human-approved in the window</p>
        </Card>
        <Card className="p-5">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Rejected
          </p>
          <p className="mt-2 text-2xl font-semibold tabular-nums">
            {breakdown.isPending ? "…" : (breakdown.data?.status_counts.rejected ?? 0)}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">Rejected in the window</p>
        </Card>
        <Card className="p-5">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Turnaround
          </p>
          <p className="mt-2 text-2xl font-semibold tabular-nums">
            {breakdown.data?.turnaround.average_hours !== null &&
            breakdown.data?.turnaround.average_hours !== undefined
              ? `${breakdown.data.turnaround.average_hours.toFixed(1)} h`
              : "—"}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            Average decision time · {pendingTotal} past due
          </p>
        </Card>
      </div>

      {breakdown.data && breakdown.data.by_department.length > 0 ? (
        <Card>
          <h3 className="text-sm font-semibold">Risk mix in your scope</h3>
          <div className="mt-3 flex flex-wrap gap-2">
            {riskCounts.map((bucket) => (
              <Badge
                key={bucket.level}
                tone={
                  bucket.level === "high"
                    ? "danger"
                    : bucket.level === "medium"
                      ? "warning"
                      : bucket.level === "low"
                        ? "success"
                        : "neutral"
                }
              >
                {humanise(bucket.level)} · {bucket.count}
              </Badge>
            ))}
          </div>
        </Card>
      ) : null}

      <Card className="p-0">
        <form
          className="grid gap-3 border-b border-border p-4 sm:grid-cols-2 lg:grid-cols-4"
          onSubmit={(event) => {
            event.preventDefault();
            setPage(1);
            setSearch(searchInput.trim());
          }}
        >
          <div className="space-y-1.5 lg:col-span-2">
            <Label htmlFor="approval-search">Search</Label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                id="approval-search"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
                placeholder="Expense number, title, merchant or employee"
                className="pl-9"
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="approval-status">Status</Label>
            <Select
              id="approval-status"
              value={status}
              onChange={(event) => {
                setStatus(event.target.value as ApprovalRequestStatus | "");
                setPage(1);
              }}
            >
              {STATUS_OPTIONS.map((option) => (
                <option key={option.value || "all"} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="approval-category">Category</Label>
            <Select
              id="approval-category"
              value={categoryId}
              onChange={(event) => {
                setCategoryId(event.target.value);
                setPage(1);
              }}
            >
              <option value="">All categories</option>
              {categories.data?.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="approval-department">Department</Label>
            <Select
              id="approval-department"
              value={departmentId}
              onChange={(event) => {
                setDepartmentId(event.target.value);
                setPage(1);
              }}
            >
              <option value="">All departments</option>
              {departments.data?.map((department) => (
                <option key={department.id} value={department.id}>
                  {department.name}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="approval-from">Submitted from</Label>
            <Input
              id="approval-from"
              type="date"
              value={dateFrom}
              onChange={(event) => {
                setDateFrom(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="approval-to">Submitted to</Label>
            <Input
              id="approval-to"
              type="date"
              value={dateTo}
              onChange={(event) => {
                setDateTo(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="approval-min">Min amount</Label>
            <Input
              id="approval-min"
              inputMode="decimal"
              value={minAmount}
              onChange={(event) => {
                setMinAmount(event.target.value);
                setPage(1);
              }}
              placeholder="0.00"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="approval-max">Max amount</Label>
            <Input
              id="approval-max"
              inputMode="decimal"
              value={maxAmount}
              onChange={(event) => {
                setMaxAmount(event.target.value);
                setPage(1);
              }}
              placeholder="1000.00"
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="approval-sort">Sort</Label>
            <Select
              id="approval-sort"
              value={sort}
              onChange={(event) => {
                setSort(event.target.value);
                setPage(1);
              }}
            >
              {SORT_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </div>
          <div className="flex items-end gap-2 lg:col-span-2">
            <Button type="submit">Apply</Button>
            <Button type="button" variant="ghost" onClick={resetFilters}>
              Reset
            </Button>
          </div>
        </form>

        {queue.isError ? (
          <ErrorState
            title="Approvals could not be loaded"
            error={queue.error}
            onRetry={() => queue.refetch()}
          />
        ) : queue.isPending ? (
          <LoadingRows />
        ) : data && data.items.length === 0 ? (
          <EmptyState
            title={status === "pending" ? "No approvals waiting" : "No approvals match these filters"}
            description={
              status === "pending"
                ? "When an expense is routed to you it appears here with its AI risk assessment."
                : "Try clearing a filter or widening the date range."
            }
            action={
              <Button variant="outline" size="sm" className="mt-2" onClick={resetFilters}>
                Clear filters
              </Button>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
                  <th scope="col" className="px-4 py-3 font-medium">Expense</th>
                  <th scope="col" className="px-4 py-3 font-medium">Employee</th>
                  <th scope="col" className="px-4 py-3 font-medium">Department</th>
                  <th scope="col" className="px-4 py-3 font-medium">Category</th>
                  <th scope="col" className="px-4 py-3 text-right font-medium">Amount</th>
                  <th scope="col" className="px-4 py-3 font-medium">Risk</th>
                  <th scope="col" className="px-4 py-3 font-medium">Status</th>
                  <th scope="col" className="px-4 py-3 font-medium">Requested</th>
                  <th scope="col" className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {data?.items.map((request) => (
                  <tr key={request.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3">
                      <p className="font-medium">{request.expense.title}</p>
                      <p className="text-xs text-muted-foreground">
                        {request.expense.expense_number} · {request.routing_reason}
                      </p>
                    </td>
                    <td className="px-4 py-3">{request.expense.submitter.full_name}</td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {request.expense.department.name}
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {request.expense.category.name}
                    </td>
                    <td className="px-4 py-3 text-right font-medium tabular-nums">
                      {formatMoney(request.expense.amount, request.expense.currency)}
                    </td>
                    <td className="px-4 py-3">
                      <RiskBadge score={request.expense.risk?.score} />
                    </td>
                    <td className="px-4 py-3">
                      {request.status === "pending" ? (
                        <StatusBadge status={request.expense.status} />
                      ) : (
                        <Badge tone={request.status === "approved" ? "success" : "danger"}>
                          {request.status}
                        </Badge>
                      )}
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {formatDateTime(request.requested_at)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Button asChild size="sm" variant="outline">
                        <Link to={`/approvals/${request.id}`}>
                          {request.status === "pending" ? "Review" : "View"}
                        </Link>
                      </Button>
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
          isFetching={queue.isFetching}
          onChange={setPage}
          noun="request"
        />
      ) : null}

    </section>
  );
}
