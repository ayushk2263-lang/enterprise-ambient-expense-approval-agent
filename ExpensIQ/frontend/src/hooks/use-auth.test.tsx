import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";

import { ApiError } from "@/lib/api-client";
import { AuthProvider, useAuth } from "@/hooks/use-auth";
import { makeQueryClient } from "@/test/render";

const authApi = vi.hoisted(() => ({
  me: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
}));

vi.mock("@/lib/api", () => ({ authApi }));

const USER = { id: "u-1", full_name: "Eve Employee", roles: ["employee"] };

function Consumer() {
  const { user, status, login, logout } = useAuth();
  return (
    <div>
      <p data-testid="status">{status}</p>
      <p data-testid="user">{user?.full_name ?? "none"}</p>
      <button onClick={() => void login("eve@example.com", "secret")}>sign in</button>
      <button onClick={() => void logout()}>sign out</button>
    </div>
  );
}

function renderProvider() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <AuthProvider>
        <Consumer />
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe("session state", () => {
  it("is anonymous when the profile request is unauthorized", async () => {
    authApi.me.mockRejectedValue(new ApiError(401, "UNAUTHENTICATED", "Authentication required."));
    renderProvider();

    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("anonymous"));
    expect(screen.getByTestId("user")).toHaveTextContent("none");
  });

  it("is authenticated when a profile is returned", async () => {
    authApi.me.mockResolvedValue(USER);
    renderProvider();

    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    expect(screen.getByTestId("user")).toHaveTextContent("Eve Employee");
  });

  it("loads the profile after a successful login", async () => {
    authApi.me
      .mockRejectedValueOnce(new ApiError(401, "UNAUTHENTICATED", "Authentication required."))
      .mockResolvedValue(USER);
    authApi.login.mockResolvedValue({});
    renderProvider();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("anonymous"));

    await userEvent.setup().click(screen.getByRole("button", { name: "sign in" }));

    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));
    expect(authApi.login).toHaveBeenCalledWith("eve@example.com", "secret");
  });

  it("clears the session on logout even if the request fails", async () => {
    authApi.me
      .mockResolvedValueOnce(USER)
      .mockRejectedValue(new ApiError(401, "UNAUTHENTICATED", "Authentication required."));
    authApi.logout.mockRejectedValue(new ApiError(500, "INTERNAL", "boom"));
    renderProvider();
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("authenticated"));

    await userEvent.setup().click(screen.getByRole("button", { name: "sign out" }));

    await waitFor(() => expect(screen.getByTestId("user")).toHaveTextContent("none"));
    expect(authApi.logout).toHaveBeenCalledTimes(1);
  });
});
