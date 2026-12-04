import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Bell, CheckCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, Select } from "@/components/ui/field";
import {
  EmptyState,
  ErrorState,
  LoadingRows,
  PageHeader,
  Pagination,
} from "@/components/ui/states";
import { notificationApi } from "@/lib/api";
import { formatDateTime, humanise } from "@/lib/format";

const PAGE_SIZE = 15;

export function NotificationsPage() {
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [unreadOnly, setUnreadOnly] = useState(false);

  const feed = useQuery({
    queryKey: ["notifications", { page, unreadOnly }],
    queryFn: () => notificationApi.list({ page, page_size: PAGE_SIZE, unread_only: unreadOnly }),
    placeholderData: keepPreviousData,
  });

  const invalidate = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["notifications"] }),
    ]);

  const markRead = useMutation({
    mutationFn: (id: string) => notificationApi.markRead(id),
    onSuccess: invalidate,
  });

  const markAll = useMutation({
    mutationFn: () => notificationApi.markAllRead(),
    onSuccess: invalidate,
  });

  const data = feed.data;

  return (
    <section className="space-y-6">
      <PageHeader
        title="Notifications"
        description="Approval requests, decisions and policy alerts for your account."
        actions={
          <Button
            variant="outline"
            disabled={markAll.isPending}
            onClick={() => markAll.mutate()}
          >
            <CheckCheck aria-hidden="true" />
            Mark all as read
          </Button>
        }
      />

      <Card className="p-0">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border p-4">
          <p className="text-sm text-muted-foreground">
            {data ? `${data.total} notification${data.total === 1 ? "" : "s"}` : "Loading…"}
          </p>
          <Select
            aria-label="Filter notifications"
            className="w-48"
            value={unreadOnly ? "unread" : "all"}
            onChange={(event) => {
              setUnreadOnly(event.target.value === "unread");
              setPage(1);
            }}
          >
            <option value="all">All notifications</option>
            <option value="unread">Unread only</option>
          </Select>
        </div>

        {feed.isError ? (
          <ErrorState
            title="Notifications could not be loaded"
            error={feed.error}
            onRetry={() => feed.refetch()}
          />
        ) : feed.isPending ? (
          <LoadingRows rows={6} />
        ) : data && data.items.length === 0 ? (
          <EmptyState
            title={unreadOnly ? "You are all caught up" : "No notifications yet"}
            description="Expense and approval activity relevant to you appears here."
          />
        ) : (
          <ul className="divide-y divide-border">
            {data?.items.map((notification) => (
              <li
                key={notification.id}
                className={`flex flex-wrap items-start gap-3 px-4 py-4 ${
                  notification.read_at ? "" : "bg-primary/5"
                }`}
              >
                <span
                  aria-hidden="true"
                  className={`mt-1 h-2 w-2 shrink-0 rounded-full ${
                    notification.read_at ? "bg-muted-foreground/30" : "bg-primary"
                  }`}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-sm font-medium">{notification.title}</p>
                    <Badge>{humanise(notification.type)}</Badge>
                  </div>
                  {notification.body ? (
                    <p className="mt-1 text-sm text-muted-foreground">{notification.body}</p>
                  ) : null}
                  <p className="mt-1 text-xs text-muted-foreground">
                    {formatDateTime(notification.created_at)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {notification.expense_id ? (
                    <Button asChild size="sm" variant="ghost">
                      <Link to={`/expenses/${notification.expense_id}`}>Open expense</Link>
                    </Button>
                  ) : null}
                  {notification.read_at ? null : (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={markRead.isPending}
                      onClick={() => markRead.mutate(notification.id)}
                    >
                      Mark read
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {data ? (
        <Pagination
          page={data.page}
          totalPages={data.total_pages}
          total={data.total}
          isFetching={feed.isFetching}
          onChange={setPage}
          noun="notification"
        />
      ) : null}

      <p className="flex items-center gap-2 px-1 text-xs text-muted-foreground">
        <Bell className="h-3.5 w-3.5" aria-hidden="true" />
        Email delivery is not configured in this deployment; notifications are in-app only.
      </p>
    </section>
  );
}
