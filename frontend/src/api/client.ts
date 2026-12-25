import type {
  AgentKeyInfo,
  Digest,
  IdentityFile,
  IdentityOverview,
  Project,
  ProjectSummary,
  SyncReport,
  Memory,
  CreateMemoryRequest,
  UpdateMemoryRequest,
  SearchRequest,
  SearchResult,
  Stats,
  TagCount,
  HealthStatus,
} from "../types";

const API_BASE = "/api";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function getCsrfToken(): string {
  const match = document.cookie.match(/csrftoken=([^;]+)/);
  return match ? match[1] : "";
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  // Include CSRF token for unsafe methods (required by SessionAuthentication)
  if (options?.method && options.method !== "GET") {
    headers["X-CSRFToken"] = getCsrfToken();
  }

  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "same-origin",
    headers: { ...headers, ...options?.headers },
    ...options,
  });
  if (!res.ok) {
    const error = await res.json().catch(() => ({ error: res.statusText }));
    throw new ApiError(
      error.error || error.detail || res.statusText,
      res.status,
      error.code,
    );
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export const api = {
  // Health
  health: () => request<HealthStatus>("/health/"),

  // Memories
  listMemories: () => request<Memory[]>("/memories/"),
  getMemory: (id: string) => request<Memory>(`/memories/${id}/`),
  createMemory: (data: CreateMemoryRequest) =>
    request<Memory>("/memories/", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  updateMemory: (id: string, data: UpdateMemoryRequest) =>
    request<Memory>(`/memories/${id}/`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteMemory: (id: string) =>
    request<void>(`/memories/${id}/`, { method: "DELETE" }),

  // Search
  search: (data: SearchRequest) =>
    request<SearchResult[]>("/search/", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  // Stats & Tags
  stats: () => request<Stats>("/stats/"),
  tags: () => request<TagCount[]>("/tags/"),

  // Projects
  listProjects: () => request<ProjectSummary[]>("/projects/"),
  getProject: (domain: string) =>
    request<Project>(`/projects/${encodeURIComponent(domain)}/`),

  // Identity
  getIdentity: () => request<IdentityOverview>("/identity/"),
  getIdentityFile: (path: string) =>
    request<IdentityFile>(`/identity/file/?path=${encodeURIComponent(path)}`),
  saveIdentityFile: (data: {
    path: string;
    content: string;
    /** Hash of the version being edited; null creates a new file. */
    base_sha256: string | null;
  }) =>
    request<{ path: string; sha256: string }>("/identity/file/", {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  syncIdentity: () =>
    request<SyncReport>("/identity/sync/", { method: "POST", body: "{}" }),

  // Agent keys & digests
  listAgentKeys: () => request<AgentKeyInfo[]>("/agent-keys/"),
  listDigests: () => request<Digest[]>("/digests/"),
};
