import { Bell, Menu } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useHealth } from "@/hooks/use-health";
import { roleLabel, useAuth } from "@/hooks/use-auth";
import { findNavItem } from "@/components/layout/nav-config";
import { notificationApi } from "@/lib/api";

interface HeaderProps {
  onOpenNav: () => void;
}

function HealthIndicator() {
  const { data, isPending, isError } = useHealth();

  const state = isPending ? "checking" : isError ? "offline" : "online";
  const label =
    state === "checking" ? "Checking API" : state === "offline" ? "API offline" : "API healthy";

  return (
    <div
      className="flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1.5 text-xs font-medium"
      title={data ? `${data.status} · v${data.version}` : undefined}
    >
      <span
        aria-hidden="true"
        className={cn(
          "h-2 w-2 rounded-full",
          state === "online" && "bg-success",
          state === "offline" && "bg-destructive",
          state === "checking" && "bg-muted-foreground/50",
        )}
      />
      <span className="hidden text-muted-foreground sm:inline">{label}</span>
    </div>
  );
}

function NotificationBell() {
  const unread = useQuery({
    queryKey: ["notifications", "unread-count"],
    queryFn: notificationApi.unreadCount,
    refetchInterval: 60_000,
    retry: false,
  });
  const count = unread.data?.unread ?? 0;

  return (
    <Link
      to="/notifications"
      aria-label={count > 0 ? `Notifications, ${count} unread` : "Notifications"}
      className="relative flex h-9 w-9 items-center justify-center rounded-full border border-border bg-card text-muted-foreground hover:bg-accent hover:text-foreground"
    >
      <Bell className="h-4 w-4" aria-hidden="true" />
      {count > 0 ? (
        <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground">
          {count > 99 ? "99+" : count}
        </span>
      ) : null}
    </Link>
  );
}

function UserChip() {
  const { user } = useAuth();
  if (!user) return null;

  return (
    <Link
      to="/profile"
      className="flex items-center gap-2 rounded-full border border-border bg-card px-2 py-1.5 text-xs hover:bg-accent"
      title={`${user.full_name} · ${user.roles.map(roleLabel).join(", ")}`}
    >
      <span
        aria-hidden="true"
        className="flex h-6 w-6 items-center justify-center rounded-full bg-primary/10 text-[10px] font-semibold text-primary"
      >
        {user.full_name
          .split(" ")
          .map((part) => part[0])
          .filter(Boolean)
          .slice(0, 2)
          .join("")
          .toUpperCase()}
      </span>
      <span className="hidden max-w-[10rem] truncate font-medium sm:inline">
        {user.full_name}
      </span>
    </Link>
  );
}

export function Header({ onOpenNav }: HeaderProps) {
  const { pathname } = useLocation();
  const current = findNavItem(pathname);

  return (
    <header className="sticky top-0 z-20 border-b border-border bg-background/80 backdrop-blur">
      <div className="flex items-center gap-3 px-4 py-4 sm:px-6 lg:px-8">
        <Button
          variant="ghost"
          size="icon"
          className="lg:hidden"
          onClick={onOpenNav}
          aria-label="Open navigation"
        >
          <Menu />
        </Button>

        <div className="min-w-0 flex-1">
          <h1 className="truncate text-lg font-semibold tracking-tight">
            {current?.label ?? (pathname === "/profile" ? "Profile" : "ExpensIQ")}
          </h1>
          <p className="hidden truncate text-sm text-muted-foreground sm:block">
            {current?.description ?? "Enterprise expense approvals."}
          </p>
        </div>

        <HealthIndicator />
        <NotificationBell />
        <UserChip />
      </div>
    </header>
  );
}
