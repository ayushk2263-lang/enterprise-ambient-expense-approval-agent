import { useState } from "react";
import { Link } from "react-router-dom";
import { LogOut, Mail, Building2, BadgeCheck, IdCard } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/field";
import { FullPageSpinner } from "@/components/auth/protected-route";
import { roleLabel, useAuth } from "@/hooks/use-auth";

function formatTimestamp(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function ProfilePage() {
  const { user, logout } = useAuth();
  const [busy, setBusy] = useState(false);

  if (!user) return <FullPageSpinner />;

  const initials = user.full_name
    .split(" ")
    .map((part) => part[0])
    .filter(Boolean)
    .slice(0, 2)
    .join("")
    .toUpperCase();

  return (
    <section className="mx-auto max-w-3xl space-y-6">
      <Card>
        <div className="flex flex-wrap items-center gap-4">
          <span
            aria-hidden="true"
            className="flex h-14 w-14 items-center justify-center rounded-full bg-primary/10 text-lg font-semibold text-primary"
          >
            {initials || "U"}
          </span>
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-xl font-semibold tracking-tight">{user.full_name}</h2>
            <p className="mt-1 flex items-center gap-1.5 text-sm text-muted-foreground">
              <Mail className="h-3.5 w-3.5" aria-hidden="true" />
              {user.email}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {user.roles.map((role) => (
              <span
                key={role}
                className="inline-flex items-center gap-1 rounded-full bg-secondary px-2.5 py-1 text-xs font-semibold text-secondary-foreground"
              >
                <BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" />
                {roleLabel(role)}
              </span>
            ))}
          </div>
        </div>

        <dl className="mt-8 grid gap-6 border-t border-border pt-6 sm:grid-cols-2">
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Department
            </dt>
            <dd className="mt-1.5 flex items-center gap-1.5 text-sm">
              <Building2 className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
              {user.department ? (
                <span>
                  {user.department.name}{" "}
                  <span className="text-muted-foreground">({user.department.code})</span>
                </span>
              ) : (
                <span className="text-muted-foreground">Not assigned</span>
              )}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Employee code
            </dt>
            <dd className="mt-1.5 flex items-center gap-1.5 text-sm">
              <IdCard className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
              {user.employee_code}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Last sign-in
            </dt>
            <dd className="mt-1.5 text-sm">{formatTimestamp(user.last_login_at)}</dd>
          </div>
          <div>
            <dt className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Account status
            </dt>
            <dd className="mt-1.5 text-sm">
              {user.is_active ? "Active" : "Disabled"}
            </dd>
          </div>
        </dl>

        <div className="mt-8 flex flex-wrap gap-3 border-t border-border pt-6">
          <Button asChild variant="outline">
            <Link to="/expenses">View expenses</Link>
          </Button>
          <Button
            variant="destructive"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await logout();
              } finally {
                setBusy(false);
              }
            }}
          >
            <LogOut aria-hidden="true" />
            {busy ? "Signing out…" : "Sign out"}
          </Button>
        </div>
      </Card>

      <p className="px-1 text-xs text-muted-foreground">
        Role and permissions are assigned by a finance administrator. Changes take effect on your
        next request.
      </p>
    </section>
  );
}
