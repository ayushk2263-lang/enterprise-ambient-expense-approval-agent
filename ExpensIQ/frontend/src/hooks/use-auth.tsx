import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  type ReactNode,
} from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api-client";
import { authApi } from "@/lib/api";
import type { Me } from "@/lib/types";

export type AuthStatus = "loading" | "authenticated" | "anonymous";

interface AuthContextValue {
  user: Me | null;
  status: AuthStatus;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  hasRole: (...roles: string[]) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const meQueryKey = ["auth", "me"] as const;

function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

/**
 * Session state.
 *
 * The access token lives in an HttpOnly cookie, so the client never reads or
 * stores it. On load we ask the API who we are; a 401 means anonymous.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();

  const meQuery = useQuery<Me>({
    queryKey: meQueryKey,
    queryFn: authApi.me,
    retry: false,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const login = useCallback(
    async (email: string, password: string) => {
      await authApi.login(email, password);
      // Cookies are set by the response; fetch the profile before navigating.
      await queryClient.fetchQuery({ queryKey: meQueryKey, queryFn: authApi.me });
      await queryClient.invalidateQueries({ queryKey: ["expenses"] });
    },
    [queryClient],
  );

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } catch {
      // The server may be unreachable, but the local session must still end.
    } finally {
      queryClient.setQueryData(meQueryKey, null);
      queryClient.removeQueries({ predicate: (query) => query.queryKey !== meQueryKey });
    }
  }, [queryClient]);

  const user = meQuery.data && !isUnauthorized(meQuery.error) ? meQuery.data : null;

  const status: AuthStatus = meQuery.isPending
    ? "loading"
    : user
      ? "authenticated"
      : "anonymous";

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      status,
      login,
      logout,
      hasRole: (...roles: string[]) =>
        user ? roles.some((role) => user.roles.includes(role)) : false,
    }),
    [user, status, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return context;
}

/** Human-readable label for a role code. */
export function roleLabel(role: string): string {
  switch (role) {
    case "finance_admin":
      return "Finance Admin";
    case "manager":
      return "Manager";
    case "employee":
      return "Employee";
    default:
      return role;
  }
}
