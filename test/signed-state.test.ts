import { describe, expect, it, vi } from "vitest";
import { createSignedState, verifySignedState } from "../src/auth/signed-state";

const SECRET = "0123456789abcdef0123456789abcdef";

describe("signed OAuth state", () => {
  it("round-trips an authenticated payload", async () => {
    const value = await createSignedState({ state: "abc", request: { clientId: "claude" } }, SECRET, 600);
    await expect(verifySignedState(value, SECRET)).resolves.toEqual({
      state: "abc",
      request: { clientId: "claude" },
    });
  });

  it("rejects tampering", async () => {
    const value = await createSignedState({ state: "abc" }, SECRET, 600);
    const tampered = `${value.slice(0, -1)}${value.endsWith("a") ? "b" : "a"}`;
    await expect(verifySignedState(tampered, SECRET)).resolves.toBeNull();
  });

  it("rejects an expired payload", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-13T00:00:00Z"));
    const value = await createSignedState({ state: "abc" }, SECRET, 1);
    vi.setSystemTime(new Date("2026-08-13T00:00:02Z"));
    await expect(verifySignedState(value, SECRET)).resolves.toBeNull();
    vi.useRealTimers();
  });
});
