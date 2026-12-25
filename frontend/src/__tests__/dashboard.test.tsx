import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import App from "../App";
import type { IdentityOverview } from "../types";

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);
// The data router builds a Request per navigation. Node's own Request rejects
// jsdom's AbortSignal, and no route here has a loader to read it.
vi.stubGlobal(
  "Request",
  class {
    method = "GET";
    signal?: AbortSignal;
    constructor(
      readonly url: string,
      init?: { signal?: AbortSignal },
    ) {
      this.signal = init?.signal;
    }
  },
);

type Reply = { status?: number; body: unknown };
type Handler = (body: any) => Reply;
let handlers: Record<string, Handler>;
let calls: { route: string; body: any }[];

const HOSTILE = '<img src=x onerror="alert(1)"><script>alert(1)</script>';
const NOW = "2026-12-24T12:00:00Z";

function overview(extra: Partial<IdentityOverview> = {}): IdentityOverview {
  return {
    exists: true,
    writable: true,
    in_git: true,
    files: [
      { path: "identity.md", state: "changed", reason: null },
      { path: "context/a.md", state: "synced", reason: null },
      { path: "context/link.md", state: "linked", reason: null },
    ],
    ...extra,
  };
}

function show(path: string) {
  const router = createMemoryRouter([{ path: "*", element: <App /> }], {
    initialEntries: [path],
  });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

const editor = () => screen.findByRole<HTMLTextAreaElement>("textbox", { name: /\.md/ });
const button = (name: string | RegExp) => screen.findByRole("button", { name });
const saves = () => calls.filter((c) => c.route === "PUT /api/identity/file/");

beforeEach(() => {
  calls = [];
  handlers = {
    "GET /api/identity/": () => ({ body: overview() }),
    "GET /api/identity/file/?path=identity.md": () => ({
      body: { path: "identity.md", content: "one", sha256: "sha1" },
    }),
    "GET /api/identity/file/?path=context%2Fa.md": () => ({
      body: { path: "context/a.md", content: "topic", sha256: "shaA" },
    }),
    "PUT /api/identity/file/": (body) => ({
      body: { path: body.path, sha256: "sha2" },
    }),
  };
  mockFetch.mockReset();
  mockFetch.mockImplementation(async (url: string, init?: RequestInit) => {
    const route = `${init?.method ?? "GET"} ${url}`;
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ route, body });
    const handler = handlers[route];
    if (!handler) throw new Error(`unexpected request: ${route}`);
    const { status = 200, body: reply } = handler(body);
    return { ok: status < 400, status, json: async () => reply };
  });
});

describe("identity editing", () => {
  it("saves against the version it loaded, then against the saved one", async () => {
    show("/identity");
    fireEvent.click(await button(/^identity\.md/));
    fireEvent.change(await editor(), { target: { value: "two" } });
    fireEvent.click(await button("Save"));
    await screen.findByText(/^Saved\./);
    fireEvent.change(await editor(), { target: { value: "three" } });
    fireEvent.click(await button("Save"));
    await waitFor(() => expect(saves()).toHaveLength(2));
    expect(saves().map((c) => c.body)).toEqual([
      { path: "identity.md", content: "two", base_sha256: "sha1" },
      { path: "identity.md", content: "three", base_sha256: "sha2" },
    ]);
    expect(calls.some((c) => c.route.includes("sync"))).toBe(false);
  });

  async function reachConflict() {
    show("/identity");
    fireEvent.click(await button(/^identity\.md/));
    fireEvent.change(await editor(), { target: { value: "mine" } });
    handlers["PUT /api/identity/file/"] = () => ({
      status: 409,
      body: { error: "changed", code: "conflict" },
    });
    handlers["GET /api/identity/file/?path=identity.md"] = () => ({
      body: { path: "identity.md", content: "theirs", sha256: "sha9" },
    });
    fireEvent.click(await button("Save"));
    await screen.findByText("theirs");
    expect((await editor()).value).toBe("mine");
  }

  it("keeps the draft on conflict and can overwrite the disk version", async () => {
    await reachConflict();
    handlers["PUT /api/identity/file/"] = (body) => ({
      body: { path: body.path, sha256: "sha10" },
    });
    fireEvent.click(await button("Save my draft anyway"));
    await screen.findByText(/^Saved\./);
    expect(saves()[1].body).toEqual({
      path: "identity.md",
      content: "mine",
      base_sha256: "sha9",
    });
  });

  it("can take the disk version on conflict", async () => {
    await reachConflict();
    fireEvent.click(await button("Discard my draft"));
    expect((await editor()).value).toBe("theirs");
    expect(saves()).toHaveLength(1);
    expect(screen.queryByText("Unsaved changes")).toBeNull();
  });

  it("creates a new file with a null base", async () => {
    show("/identity");
    const name = await screen.findByLabelText("Name");
    fireEvent.change(name, { target: { value: "Bad Name" } });
    expect(await button("Start writing")).toBeDisabled();
    fireEvent.change(name, { target: { value: "infra" } });
    fireEvent.click(await button("Start writing"));
    fireEvent.change(await editor(), { target: { value: "notes" } });
    fireEvent.click(await button("Save"));
    await waitFor(() =>
      expect(saves()[0]?.body).toEqual({
        path: "context/infra.md",
        content: "notes",
        base_sha256: null,
      }),
    );
  });

  it("asks before discarding edits, in the page and on navigation", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const router = show("/identity");
    fireEvent.click(await button(/^identity\.md/));
    fireEvent.change(await editor(), { target: { value: "draft" } });

    fireEvent.click(await button(/^context\/a\.md/));
    fireEvent.click(screen.getByRole("link", { name: "Memories" }));
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(2));
    expect(router.state.location.pathname).toBe("/identity");
    expect((await editor()).value).toBe("draft");

    confirm.mockReturnValue(true);
    fireEvent.click(await button(/^context\/a\.md/));
    await waitFor(async () => expect((await editor()).value).toBe("topic"));
    confirm.mockRestore();
  });

  it("keeps a dirty draft while the directory is unavailable", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const router = show("/identity");
    fireEvent.click(await button(/^identity\.md/));
    fireEvent.change(await editor(), { target: { value: "draft" } });

    // The directory goes away; a failed sync refreshes the overview.
    handlers["GET /api/identity/"] = () => ({
      body: { exists: false, writable: false, in_git: false, files: [] },
    });
    handlers["POST /api/identity/sync/"] = () => ({
      status: 404,
      body: { error: "Identity directory not found.", code: "not_found" },
    });
    fireEvent.click(await button("Sync to search"));
    await screen.findByText(/directory is unavailable/);
    expect((await editor()).value).toBe("draft");
    expect(await editor()).toHaveAttribute("readonly"); // still selectable
    screen.getByText("Unsaved changes");
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    fireEvent.click(screen.getByRole("link", { name: "Memories" }));
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(router.state.location.pathname).toBe("/identity");

    handlers["GET /api/identity/"] = () => ({ body: overview() });
    fireEvent.click(await button("Check again"));
    fireEvent.click(await button("Save"));
    await screen.findByText(/^Saved\./);
    expect(saves().map((c) => c.body)).toEqual([
      { path: "identity.md", content: "draft", base_sha256: "sha1" },
    ]);
    confirm.mockRestore();
  });

  it("is view-only when the directory is not writable", async () => {
    handlers["GET /api/identity/"] = () => ({
      body: overview({ writable: false }),
    });
    show("/identity");
    await screen.findByText(/^Read-only here/);
    fireEvent.click(await button(/^identity\.md/));
    expect(await editor()).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.queryByText("New file")).toBeNull();
    expect(await button("Sync to search")).toBeEnabled();
  });

  it("does not open symlinks and warns when there is no git history", async () => {
    handlers["GET /api/identity/"] = () => ({ body: overview({ in_git: false }) });
    show("/identity");
    expect(await button(/^context\/link\.md/)).toBeDisabled();
    screen.getByText(/not in a git repository/);
  });

  it("shows a busy sync and per-file sync errors", async () => {
    handlers["POST /api/identity/sync/"] = () => ({
      status: 409,
      body: { error: "already running", code: "sync_busy" },
    });
    show("/identity");
    fireEvent.click(await button("Sync to search"));
    await screen.findByText(/already running/);

    const empty = {
      created: [], updated: [], skipped: [], orphaned: [], duplicates: [],
      rejected: [], errors: ["identity.md: ConnectError"], pruned: [], repaired: [],
    };
    handlers["POST /api/identity/sync/"] = () => ({ body: empty });
    fireEvent.click(await button("Sync to search"));
    await screen.findByText("identity.md: ConnectError");
    screen.getByText(/finished with errors/);
  });
});

describe("stored content is text, never HTML", () => {
  const entry = { id: "1", content: HOSTILE, created_at: NOW };

  function expectInert() {
    expect(document.querySelector("img, script")).toBeNull();
  }

  it("on the project pages", async () => {
    handlers["GET /api/projects/"] = () => ({
      body: [
        {
          domain: "a/b",
          memory_count: 2,
          checkpoint_count: 1,
          last_activity: NOW,
          status: entry,
        },
      ],
    });
    handlers["GET /api/projects/a%2Fb/"] = () => ({
      body: {
        domain: "a/b",
        status: entry,
        checkpoint_count: 1,
        checkpoints: [{ ...entry, id: "2" }],
      },
    });
    show("/");
    fireEvent.click(await screen.findByText(HOSTILE));
    await waitFor(() => expect(screen.getAllByText(HOSTILE)).toHaveLength(2));
    screen.getByRole("heading", { name: "a/b" });
    expectInert();
  });

  it("in digests, next to agent keys", async () => {
    handlers["GET /api/health/"] = () => ({ body: { status: "ok", database: true } });
    handlers["GET /api/stats/"] = () => ({
      body: { total: 0, by_source: {}, top_tags: [], date_range: null },
    });
    handlers["GET /api/digests/"] = () => ({ body: [entry] });
    handlers["GET /api/agent-keys/"] = () => ({
      body: [
        {
          name: "codex",
          default_domain: "engram",
          allowed_domains: ["engram"],
          is_active: false,
          created_at: NOW,
          last_used_at: null,
        },
      ],
    });
    show("/settings");
    await screen.findByText(HOSTILE);
    await screen.findByText("(revoked)");
    expectInert();
  });
});
