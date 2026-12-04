import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Behaviour of the typed API client.
 *
 * The refresh path is the security-relevant part: an expired access token must
 * be recovered exactly once, concurrent failures must share one refresh, and the
 * refresh endpoints themselves must never recurse.
 */

type ApiClientModule = typeof import("@/lib/api-client");

let client: ApiClientModule;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function errorEnvelope(code: string, message: string, status: number): Response {
  return json({ error: { code, message, details: [] }, request_id: "req-1" }, status);
}

beforeEach(async () => {
  // The refresh promise is module state; a fresh module per test isolates it.
  vi.resetModules();
  client = await import("@/lib/api-client");
});

describe("request handling", () => {
  it("returns parsed JSON for a successful request", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(client.apiRequest<{ ok: boolean }>("/categories")).resolves.toEqual({
      ok: true,
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("returns undefined for 204 responses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));

    await expect(client.apiRequest("/auth/logout", { method: "POST" })).resolves.toBeUndefined();
  });

  it("translates the backend error envelope into ApiError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(errorEnvelope("INVALID_STATE_TRANSITION", "Nope.", 409)),
    );

    await expect(client.apiRequest("/expenses/1")).rejects.toMatchObject({
      name: "ApiError",
      status: 409,
      code: "INVALID_STATE_TRANSITION",
      message: "Nope.",
      requestId: "req-1",
    });
  });

  it("sends the double-submit CSRF header for mutations only", async () => {
    document.cookie = "expensiq_csrf=csrf-token-value";
    // A Response body can only be read once, so every call needs a fresh one.
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(json({})));
    vi.stubGlobal("fetch", fetchMock);

    await client.apiRequest("/expenses", { method: "POST", body: { amount: "10.00" } });
    await client.apiRequest("/expenses");

    const postInit = fetchMock.mock.calls[0][1] as RequestInit;
    const getInit = fetchMock.mock.calls[1][1] as RequestInit;
    expect((postInit.headers as Record<string, string>)["X-CSRF-Token"]).toBe(
      "csrf-token-value",
    );
    expect((getInit.headers as Record<string, string>)["X-CSRF-Token"]).toBeUndefined();
    expect(postInit.credentials).toBe("include");
  });

  it("does not JSON-encode FormData bodies", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({}));
    vi.stubGlobal("fetch", fetchMock);
    const form = new FormData();
    form.append("file", new Blob(["data"]), "receipt.png");

    await client.apiRequest("/expenses/1/receipts", { method: "POST", body: form });

    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.body).toBe(form);
    expect((init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
  });
});

describe("expired access token", () => {
  it("refreshes once and replays the original request", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(errorEnvelope("UNAUTHENTICATED", "Authentication required.", 401))
      .mockResolvedValueOnce(json({ status: "ok" }))
      .mockResolvedValueOnce(json({ items: [] }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(client.apiRequest("/expenses")).resolves.toEqual({ items: [] });

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(String(fetchMock.mock.calls[1][0])).toContain("/auth/refresh");
    expect(String(fetchMock.mock.calls[2][0])).toContain("/expenses");
  });

  it("shares a single refresh between concurrent 401s", async () => {
    let resolveRefresh: (value: Response) => void = () => {};
    const refreshGate = new Promise<Response>((resolve) => {
      resolveRefresh = resolve;
    });
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/auth/refresh")) return refreshGate;
      // First attempt for both requests fails; replays carry a marker header.
      return errorEnvelope("UNAUTHENTICATED", "Authentication required.", 401);
    });
    vi.stubGlobal("fetch", fetchMock);

    const first = client.apiRequest("/expenses");
    const second = client.apiRequest("/categories");
    // Let both initial attempts fail and join the in-flight refresh.
    await Promise.resolve();
    await Promise.resolve();
    resolveRefresh(json({ status: "ok" }));

    // Both replays still fail (the mock always 401s), which proves the replay
    // happened without a second refresh call.
    await expect(first).rejects.toBeInstanceOf(client.ApiError);
    await expect(second).rejects.toBeInstanceOf(client.ApiError);

    const refreshCalls = fetchMock.mock.calls.filter((call) =>
      String(call[0]).includes("/auth/refresh"),
    );
    expect(refreshCalls).toHaveLength(1);
  });

  it("does not retry when the refresh itself fails", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(errorEnvelope("UNAUTHENTICATED", "Authentication required.", 401))
      .mockResolvedValueOnce(errorEnvelope("REFRESH_INVALID", "Session expired.", 401));
    vi.stubGlobal("fetch", fetchMock);

    await expect(client.apiRequest("/expenses")).rejects.toMatchObject({
      status: 401,
      code: "UNAUTHENTICATED",
    });
    // Original request + one refresh attempt; no replay.
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("never refreshes the login or refresh endpoints", async () => {
    const fetchMock = vi
      .fn()
      .mockImplementation(() =>
        Promise.resolve(errorEnvelope("INVALID_CREDENTIALS", "Bad credentials.", 401)),
      );
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      client.apiRequest("/auth/login", { method: "POST", body: {} }),
    ).rejects.toMatchObject({ code: "INVALID_CREDENTIALS" });
    await expect(client.apiRequest("/auth/refresh", { method: "POST", body: {} })).rejects
      .toMatchObject({ code: "INVALID_CREDENTIALS" });

    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
