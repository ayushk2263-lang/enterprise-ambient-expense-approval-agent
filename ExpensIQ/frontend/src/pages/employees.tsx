import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, Search, UserRound } from "lucide-react";

import { ActiveBadge, Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, FieldError, Input, Label, Select } from "@/components/ui/field";
import { ConfirmDialog } from "@/components/ui/dialog";
import {
  EmptyState,
  ErrorState,
  InlineError,
  LoadingRows,
  PageHeader,
  Pagination,
} from "@/components/ui/states";
import { useAuth } from "@/hooks/use-auth";
import { peopleApi } from "@/lib/api";
import { formatDate, humanise } from "@/lib/format";
import { ApiError } from "@/lib/api-client";
import type { UserSummary } from "@/lib/types";

const PAGE_SIZE = 15;
const ROLES = ["employee", "manager", "finance_admin"] as const;

export function EmployeesPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [role, setRole] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<UserSummary | null>(null);
  const [roles, setRoles] = useState<string[]>([]);
  const [deactivating, setDeactivating] = useState<UserSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [departmentCode, setDepartmentCode] = useState("");
  const [departmentName, setDepartmentName] = useState("");
  const [departmentError, setDepartmentError] = useState<string | null>(null);

  const users = useQuery({
    queryKey: ["users", { search, role, activeFilter, page }],
    queryFn: () =>
      peopleApi.users({
        page,
        page_size: PAGE_SIZE,
        q: search || undefined,
        role: role || undefined,
        is_active: activeFilter ? activeFilter === "active" : undefined,
      }),
    placeholderData: keepPreviousData,
  });

  const departments = useQuery({
    queryKey: ["departments", "all"],
    queryFn: () => peopleApi.departments(true),
    staleTime: 120_000,
  });

  const invalidate = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["users"] }),
      queryClient.invalidateQueries({ queryKey: ["departments"] }),
      queryClient.invalidateQueries({ queryKey: ["auth", "me"] }),
    ]);

  const saveRoles = useMutation({
    mutationFn: (payload: { id: string; roles: string[] }) =>
      peopleApi.setRoles(payload.id, payload.roles),
    onSuccess: async () => {
      setEditing(null);
      setError(null);
      await invalidate();
    },
    onError: (err) => {
      setError(
        err instanceof ApiError
          ? err.code === "LAST_FINANCE_ADMIN"
            ? "This is the last active finance admin; the role cannot be removed."
            : err.message
          : "Roles could not be updated.",
      );
    },
  });

  const deactivate = useMutation({
    mutationFn: (id: string) => peopleApi.deactivate(id),
    onSuccess: async () => {
      setDeactivating(null);
      setError(null);
      await invalidate();
    },
    onError: (err) => {
      setError(
        err instanceof ApiError
          ? err.code === "LAST_FINANCE_ADMIN"
            ? "The last active finance admin cannot be deactivated."
            : err.message
          : "The account could not be deactivated.",
      );
    },
  });

  const createDepartment = useMutation({
    mutationFn: () =>
      peopleApi.createDepartment({ code: departmentCode, name: departmentName }),
    onSuccess: async () => {
      setDepartmentCode("");
      setDepartmentName("");
      setDepartmentError(null);
      await invalidate();
    },
    onError: (err) => {
      setDepartmentError(
        err instanceof ApiError ? err.message : "The department could not be created.",
      );
    },
  });

  const toggleDepartment = useMutation({
    mutationFn: (payload: { id: string; is_active: boolean }) =>
      peopleApi.updateDepartment(payload.id, { is_active: payload.is_active }),
    onSuccess: invalidate,
  });

  const data = users.data;

  return (
    <section className="space-y-6">
      <PageHeader
        title="Employees"
        description="People, roles and departments. The last active finance admin is protected by the server."
      />

      {error ? <InlineError>{error}</InlineError> : null}

      <Card className="p-0">
        <div className="flex flex-wrap items-end gap-3 border-b border-border p-4">
          <div className="min-w-0 flex-1 basis-64 space-y-1.5">
            <Label htmlFor="people-search">Search</Label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                id="people-search"
                value={searchInput}
                className="pl-9"
                placeholder="Name, email or employee code"
                onChange={(event) => setSearchInput(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    setSearch(searchInput.trim());
                    setPage(1);
                  }
                }}
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="people-role">Role</Label>
            <Select
              id="people-role"
              value={role}
              onChange={(event) => {
                setRole(event.target.value);
                setPage(1);
              }}
            >
              <option value="">All roles</option>
              {ROLES.map((code) => (
                <option key={code} value={code}>
                  {humanise(code)}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="people-status">Account</Label>
            <Select
              id="people-status"
              value={activeFilter}
              onChange={(event) => {
                setActiveFilter(event.target.value);
                setPage(1);
              }}
            >
              <option value="">All accounts</option>
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </Select>
          </div>
          <Button
            variant="outline"
            onClick={() => {
              setSearch(searchInput.trim());
              setPage(1);
            }}
          >
            Apply
          </Button>
        </div>

        {users.isError ? (
          <ErrorState
            title="Employees could not be loaded"
            error={users.error}
            onRetry={() => users.refetch()}
          />
        ) : users.isPending ? (
          <LoadingRows />
        ) : data && data.items.length === 0 ? (
          <EmptyState title="No employees match these filters" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
                  <th scope="col" className="px-4 py-3 font-medium">Employee</th>
                  <th scope="col" className="px-4 py-3 font-medium">Roles</th>
                  <th scope="col" className="px-4 py-3 font-medium">Department</th>
                  <th scope="col" className="px-4 py-3 font-medium">Account</th>
                  <th scope="col" className="px-4 py-3 font-medium">Joined</th>
                  <th scope="col" className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {data?.items.map((member) => (
                  <tr key={member.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-3">
                      <p className="font-medium">{member.full_name}</p>
                      <p className="text-xs text-muted-foreground">
                        {member.email} · {member.employee_code}
                      </p>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1">
                        {member.roles.map((code) => (
                          <Badge key={code}>{humanise(code)}</Badge>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {member.department?.name ?? "Unassigned"}
                    </td>
                    <td className="px-4 py-3">
                      <ActiveBadge active={member.is_active} />
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {formatDate(member.created_at)}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setEditing(member);
                            setRoles(member.roles);
                            setError(null);
                          }}
                        >
                          Roles
                        </Button>
                        {member.is_active && member.id !== user?.id ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setDeactivating(member)}
                          >
                            Deactivate
                          </Button>
                        ) : null}
                      </div>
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
          isFetching={users.isFetching}
          onChange={setPage}
          noun="employee"
        />
      ) : null}

      <Card>
        <div className="flex items-center gap-2">
          <Building2 className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
          <h3 className="text-sm font-semibold">Departments</h3>
        </div>

        {departments.isPending ? (
          <p className="mt-3 text-sm text-muted-foreground">Loading…</p>
        ) : departments.data && departments.data.length > 0 ? (
          <ul className="mt-3 divide-y divide-border">
            {departments.data.map((department) => (
              <li key={department.id} className="flex flex-wrap items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">
                    {department.name} <span className="text-xs text-muted-foreground">({department.code})</span>
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {department.member_count} member{department.member_count === 1 ? "" : "s"} ·
                    manager {department.manager?.full_name ?? "unassigned"} · {department.currency}
                  </p>
                </div>
                <ActiveBadge active={department.is_active} />
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={toggleDepartment.isPending}
                  onClick={() =>
                    toggleDepartment.mutate({
                      id: department.id,
                      is_active: !department.is_active,
                    })
                  }
                >
                  {department.is_active ? "Deactivate" : "Activate"}
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-muted-foreground">No departments yet.</p>
        )}

        <form
          className="mt-4 grid gap-3 border-t border-border pt-4 sm:grid-cols-3"
          onSubmit={(event) => {
            event.preventDefault();
            createDepartment.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="dept-code">New department code</Label>
            <Input
              id="dept-code"
              value={departmentCode}
              onChange={(event) => setDepartmentCode(event.target.value)}
              placeholder="SALES"
              required
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="dept-name">Name</Label>
            <Input
              id="dept-name"
              value={departmentName}
              onChange={(event) => setDepartmentName(event.target.value)}
              placeholder="Sales"
              required
            />
          </div>
          <div className="flex items-end">
            <Button type="submit" variant="outline" disabled={createDepartment.isPending}>
              {createDepartment.isPending ? "Creating…" : "Create department"}
            </Button>
          </div>
          {departmentError ? (
            <div className="sm:col-span-3">
              <FieldError>{departmentError}</FieldError>
            </div>
          ) : null}
        </form>
      </Card>

      <ConfirmDialog
        open={editing !== null}
        title={`Roles for ${editing?.full_name ?? ""}`}
        description="At least one role is required. Changes are audited and take effect immediately."
        confirmLabel="Save roles"
        busy={saveRoles.isPending}
        confirmDisabled={roles.length === 0}
        onConfirm={() => editing && saveRoles.mutate({ id: editing.id, roles })}
        onClose={() => setEditing(null)}
      >
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">Assigned roles</legend>
          {ROLES.map((code) => (
            <label key={code} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="h-4 w-4"
                checked={roles.includes(code)}
                onChange={(event) =>
                  setRoles((current) =>
                    event.target.checked
                      ? [...current, code]
                      : current.filter((item) => item !== code),
                  )
                }
              />
              {humanise(code)}
            </label>
          ))}
        </fieldset>
        {error ? <InlineError>{error}</InlineError> : null}
      </ConfirmDialog>

      <ConfirmDialog
        open={deactivating !== null}
        title={`Deactivate ${deactivating?.full_name ?? ""}`}
        description="The account can no longer sign in and its refresh tokens are rejected. This does not delete their expense history."
        confirmLabel="Deactivate account"
        confirmVariant="destructive"
        busy={deactivate.isPending}
        onConfirm={() => deactivating && deactivate.mutate(deactivating.id)}
        onClose={() => setDeactivating(null)}
      >
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <UserRound className="h-4 w-4" aria-hidden="true" />
          {deactivating?.email}
        </p>
      </ConfirmDialog>
    </section>
  );
}
