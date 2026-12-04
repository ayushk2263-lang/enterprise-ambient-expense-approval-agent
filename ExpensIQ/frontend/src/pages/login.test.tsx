import { describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { LoginPage } from "@/pages/login";
import { ApiError } from "@/lib/api-client";
import { renderWithProviders } from "@/test/render";

const auth = vi.hoisted(() => ({
  current: {
    status: "anonymous" as "anonymous" | "authenticated" | "loading",
    user: null,
    login: vi.fn(),
    logout: vi.fn(),
    hasRole: () => false,
  },
}));

vi.mock("@/hooks/use-auth", () => ({
  useAuth: () => auth.current,
}));

function renderLogin() {
  return renderWithProviders(<LoginPage />, {
    route: "/login",
    path: "/login",
    routes: { "/": <p>workspace home</p> },
  });
}

describe("login form", () => {
  it("labels its inputs and reports missing fields", async () => {
    const user = userEvent.setup();
    renderLogin();

    // Accessible names come from the associated <label> elements.
    expect(screen.getByLabelText("Work email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Email is required")).toBeInTheDocument();
    expect(await screen.findByText("Password is required")).toBeInTheDocument();
    expect(auth.current.login).not.toHaveBeenCalled();
  });

  it("rejects a malformed email address", async () => {
    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByLabelText("Work email"), "not-an-email");
    await user.type(screen.getByLabelText("Password"), "secret-value");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Enter a valid email address")).toBeInTheDocument();
    expect(auth.current.login).not.toHaveBeenCalled();
  });

  it("shows the server message for invalid credentials", async () => {
    auth.current.login.mockRejectedValueOnce(
      new ApiError(401, "INVALID_CREDENTIALS", "Email or password is incorrect."),
    );
    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByLabelText("Work email"), "employee@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Email or password is incorrect.");
  });

  it("explains a locked account instead of echoing the raw code", async () => {
    auth.current.login.mockRejectedValueOnce(
      new ApiError(423, "ACCOUNT_LOCKED", "Account locked."),
    );
    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByLabelText("Work email"), "employee@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many failed attempts. This account is temporarily locked.",
    );
  });

  it("signs in and navigates to the workspace", async () => {
    auth.current.login.mockResolvedValueOnce(undefined);
    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByLabelText("Work email"), "employee@example.com");
    await user.type(screen.getByLabelText("Password"), "correct-horse");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("workspace home")).toBeInTheDocument();
    expect(auth.current.login).toHaveBeenCalledWith("employee@example.com", "correct-horse");
  });

  it("shows a loading label while submitting", async () => {
    let resolveLogin: () => void = () => {};
    auth.current.login.mockImplementationOnce(
      () => new Promise<void>((resolve) => {
        resolveLogin = resolve;
      }),
    );
    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByLabelText("Work email"), "employee@example.com");
    await user.type(screen.getByLabelText("Password"), "correct-horse");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    const busy = await screen.findByRole("button", { name: "Signing in…" });
    expect(busy).toBeDisabled();

    resolveLogin();
    expect(await screen.findByText("workspace home")).toBeInTheDocument();
  });
});
