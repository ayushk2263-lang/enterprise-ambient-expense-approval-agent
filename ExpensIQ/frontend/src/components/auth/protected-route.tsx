import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { useAuth } from "@/hooks/use-auth";
import { Forbidden } from "@/pages/forbidden";

export function FullPageSpinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center gap-3">
      <span
        aria-hidden="true"
        className="h-8 w-8 animate-spin rounded-full border-2 border-muted border-t-primary"
      />
      <p className="text-sm text-muted-foreground">{label}</p>
    </div>
  );
}

interface ProtectedRouteProps {
  children: ReactNode;
  /** Roles allowed to see the page. Omitted means "any signed-in user". */
  roles?: string[];
}

/**
 * Client-side gate.
 *
 * This is a convenience, not a security boundary: every request is authorised
 * again by the API, which derives the role from the session.
 */
export function ProtectedRoute({ children, roles }: ProtectedRouteProps) {
  const { status, hasRole } = useAuth();
  const location = useLocation();

  if (status === "loading") {
    return <FullPageSpinner label="Verifying your session…" />;
  }

  if (status === "anonymous") {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  if (roles && roles.length > 0 && !hasRole(...roles)) {
    return <Forbidden requiredRoles={roles} />;
  }

  return <>{children}</>;
}
