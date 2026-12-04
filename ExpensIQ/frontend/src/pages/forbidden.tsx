import { Link } from "react-router-dom";
import { ShieldAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import { roleLabel } from "@/hooks/use-auth";

/**
 * Shown when a signed-in user opens a page their role cannot use. The API also
 * refuses the underlying requests.
 */
export function Forbidden({ requiredRoles }: { requiredRoles: string[] }) {
  return (
    <section className="mx-auto max-w-2xl">
      <div className="rounded-xl border border-border bg-card p-8 shadow-card">
        <span className="flex h-11 w-11 items-center justify-center rounded-full bg-destructive/10 text-destructive">
          <ShieldAlert className="h-5 w-5" aria-hidden="true" />
        </span>
        <h2 className="mt-4 text-xl font-semibold tracking-tight">Access restricted</h2>
        <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
          This page is limited to{" "}
          <span className="font-medium text-foreground">
            {requiredRoles.map(roleLabel).join(", ")}
          </span>
          . Ask a finance administrator if you need access.
        </p>
        <Button asChild variant="outline" className="mt-6">
          <Link to="/expenses">Back to expenses</Link>
        </Button>
      </div>
    </section>
  );
}
