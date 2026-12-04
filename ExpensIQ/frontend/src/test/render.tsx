import type { ReactElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

/** Build a QueryClient that never retries, so failures surface immediately. */
export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

interface Options {
  route?: string;
  /** Route pattern the element is mounted at. */
  path?: string;
  /** Extra routes (for navigation assertions). */
  routes?: Record<string, ReactElement>;
  queryClient?: QueryClient;
}

/** Render a page with the providers it expects in the real application. */
export function renderWithProviders(ui: ReactElement, options: Options = {}) {
  const { route = "/", path = "*", routes = {}, queryClient = makeQueryClient() } = options;
  const result = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path={path} element={ui} />
          {Object.entries(routes).map(([pattern, element]) => (
            <Route key={pattern} path={pattern} element={element} />
          ))}
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...result, queryClient };
}
