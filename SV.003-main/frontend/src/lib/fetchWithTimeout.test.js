import { fetchWithTimeout } from "./fetchWithTimeout";

describe("fetchWithTimeout", () => {
  const originalFetch = global.fetch;

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  function response(status) {
    return { status };
  }

  it("retries transient status codes for safe requests", async () => {
    global.fetch = jest
      .fn()
      .mockResolvedValueOnce(response(503))
      .mockResolvedValueOnce(response(200));

    const result = await fetchWithTimeout(
      "/api/clinic-registry",
      {},
      { retries: 2, retryDelayMs: 0 },
    );

    expect(result.status).toBe(200);
    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  it("does not retry mutating requests by default", async () => {
    global.fetch = jest
      .fn()
      .mockResolvedValueOnce(response(503))
      .mockResolvedValueOnce(response(200));

    const result = await fetchWithTimeout(
      "/api/invoices",
      { method: "POST", body: "{}" },
      { retries: 2, retryDelayMs: 0 },
    );

    expect(result.status).toBe(503);
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it("allows explicit retries for callers with idempotency protection", async () => {
    global.fetch = jest
      .fn()
      .mockResolvedValueOnce(response(503))
      .mockResolvedValueOnce(response(200));

    const result = await fetchWithTimeout(
      "/api/idempotent-job",
      { method: "POST", body: "{}" },
      { retries: 2, retryDelayMs: 0, retryUnsafeMethods: true },
    );

    expect(result.status).toBe(200);
    expect(global.fetch).toHaveBeenCalledTimes(2);
  });
});
