import { render, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { ProfileTimezoneSync } from "@/components/profile-timezone-sync";

vi.mock("next-auth/react", () => ({
  useSession: () => ({ data: { accessToken: "jwt" }, status: "authenticated" }),
}));

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { get: vi.fn(), patch: vi.fn() },
  setAccessToken: vi.fn(),
}));

function renderSync() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ProfileTimezoneSync />
    </QueryClientProvider>,
  );
}

// Only the zero-argument call (the browser's default zone) is faked; explicit zones stay real.
function browserZone(timeZone: string) {
  const real = Intl.DateTimeFormat;
  vi.spyOn(Intl, "DateTimeFormat").mockImplementation(function (
    ...args: ConstructorParameters<typeof Intl.DateTimeFormat>
  ) {
    const format = new real(...args);
    if (args.length > 0) return format;
    const resolved = format.resolvedOptions();
    return { resolvedOptions: () => ({ ...resolved, timeZone }) } as Intl.DateTimeFormat;
  } as unknown as typeof Intl.DateTimeFormat);
}

describe("ProfileTimezoneSync", () => {
  beforeEach(() => {
    vi.mocked(api.get).mockReset();
    vi.mocked(api.patch).mockReset();
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("saves the browser's zone for a profile still on UTC", async () => {
    browserZone("Europe/Berlin");
    vi.mocked(api.get).mockResolvedValue({ id: "u1", timezone: "UTC" });
    vi.mocked(api.patch).mockResolvedValue({ id: "u1", timezone: "Europe/Berlin" });

    renderSync();

    await waitFor(() =>
      expect(api.patch).toHaveBeenCalledWith("/users/me", { timezone: "Europe/Berlin" }),
    );
  });

  it("leaves a zone the user has already set", async () => {
    browserZone("Europe/Berlin");
    vi.mocked(api.get).mockResolvedValue({ id: "u1", timezone: "Asia/Tokyo" });

    renderSync();

    await waitFor(() => expect(api.get).toHaveBeenCalledWith("/users/me"));
    expect(api.patch).not.toHaveBeenCalled();
  });

  it("detects only once per user, so a later deliberate UTC sticks", async () => {
    browserZone("Europe/Berlin");
    localStorage.setItem("wardrowbe_timezone_detected", "u1");
    vi.mocked(api.get).mockResolvedValue({ id: "u1", timezone: "UTC" });

    renderSync();

    await waitFor(() => expect(api.get).toHaveBeenCalledWith("/users/me"));
    expect(api.patch).not.toHaveBeenCalled();
  });
});
