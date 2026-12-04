import { useQuery } from "@tanstack/react-query";

import { healthApi } from "@/lib/api-client";

export const healthQueryKey = ["health"] as const;

/**
 * Backend connectivity indicator.
 *
 * Polls the liveness endpoint so the shell can show whether the API is
 * reachable. This is real state, not a placeholder: a failing request renders
 * as offline.
 */
export function useHealth() {
  return useQuery({
    queryKey: healthQueryKey,
    queryFn: healthApi.check,
    refetchInterval: 30_000,
    refetchOnWindowFocus: false,
    retry: 1,
    staleTime: 10_000,
  });
}
