import { useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { LogOut, ShieldCheck, UserRound } from "lucide-react";

import { cn } from "@/lib/utils";
import { env } from "@/lib/env";
import { navItems } from "@/components/layout/nav-config";
import { roleLabel, useAuth } from "@/hooks/use-auth";

interface SidebarProps {
  /** Called after a navigation link is activated (closes the mobile drawer). */
  onNavigate?: () => void;
}

export function Sidebar({ onNavigate }: SidebarProps) {
  const { user, hasRole, logout } = useAuth();
  const [signingOut, setSigningOut] = useState(false);

  // Visibility only; the API decides what each role may actually do.
  const visibleItems = navItems.filter((item) => hasRole(...item.roles));

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-border bg-card">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
          <ShieldCheck className="h-5 w-5" aria-hidden="true" />
        </span>
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold tracking-tight">{env.appName}</p>
          <p className="truncate text-xs text-muted-foreground">Intelligent Approvals</p>
        </div>
      </div>

      <nav aria-label="Primary" className="flex-1 overflow-y-auto px-3 pb-4">
        <ul className="space-y-1">
          {visibleItems.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end={item.end}
                onClick={onNavigate}
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium text-muted-foreground transition-colors",
                    "hover:bg-accent hover:text-accent-foreground",
                    isActive && "bg-accent text-foreground",
                  )
                }
              >
                {({ isActive }) => (
                  <>
                    <item.icon
                      className={cn("h-4 w-4", isActive && "text-primary")}
                      aria-hidden="true"
                    />
                    <span className="truncate">{item.label}</span>
                  </>
                )}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>

      {user ? (
        <div className="border-t border-border px-4 py-4">
          <Link
            to="/profile"
            onClick={onNavigate}
            className="flex items-center gap-3 rounded-md px-1 py-1 hover:bg-accent"
          >
            <span
              aria-hidden="true"
              className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary"
            >
              {user.full_name
                .split(" ")
                .map((part) => part[0])
                .filter(Boolean)
                .slice(0, 2)
                .join("")
                .toUpperCase() || <UserRound className="h-4 w-4" />}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium">{user.full_name}</span>
              <span className="block truncate text-xs text-muted-foreground">
                {user.roles.map(roleLabel).join(" · ")}
              </span>
            </span>
          </Link>
          <button
            type="button"
            disabled={signingOut}
            onClick={async () => {
              setSigningOut(true);
              try {
                await logout();
              } finally {
                setSigningOut(false);
              }
            }}
            className="mt-2 flex w-full items-center gap-2 rounded-md px-3 py-2 text-sm font-medium text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-50"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            {signingOut ? "Signing out…" : "Sign out"}
          </button>
        </div>
      ) : null}
    </aside>
  );
}
