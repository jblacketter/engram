export interface Memory {
  id: string;
  content: string;
  source: string;
  tags: string[];
  metadata: Record<string, unknown>;
  importance: number;
  decay_factor: number;
  access_count: number;
  last_accessed: string | null;
  created_at: string;
  updated_at: string;
}

export interface CreateMemoryRequest {
  content: string;
  source?: string;
  tags?: string[];
  metadata?: Record<string, unknown>;
  importance?: number;
}

export interface UpdateMemoryRequest {
  content?: string;
  tags?: string[];
  metadata?: Record<string, unknown>;
  importance?: number;
}

export interface SearchRequest {
  query: string;
  limit?: number;
  tags?: string[];
  source?: string;
  after?: string;
  before?: string;
  semantic_weight?: number;
}

export interface SearchResult
  extends Pick<
    Memory,
    | "id"
    | "content"
    | "source"
    | "tags"
    | "metadata"
    | "importance"
    | "created_at"
    | "updated_at"
  > {
  rrf_score: number;
}

export interface Stats {
  total: number;
  by_source: Record<string, number>;
  top_tags: { tag: string; count: number }[];
  date_range: { earliest: string | null; latest: string | null } | null;
}

export interface TagCount {
  tag: string;
  count: number;
}

export interface HealthStatus {
  status: string;
  database: boolean;
}

export interface MemoryEntry {
  id: string;
  content: string;
  created_at: string;
}

export type Digest = MemoryEntry;

export interface ProjectSummary {
  domain: string;
  memory_count: number;
  checkpoint_count: number;
  last_activity: string;
  status: MemoryEntry | null;
}

export interface Project {
  domain: string;
  status: MemoryEntry | null;
  checkpoint_count: number;
  checkpoints: MemoryEntry[];
}

export type IdentityState =
  | "synced"
  | "changed"
  | "not_synced"
  | "duplicate"
  | "rejected"
  | "linked";

export interface IdentityEntry {
  path: string;
  state: IdentityState;
  reason: string | null;
}

export interface IdentityOverview {
  exists: boolean;
  writable: boolean;
  in_git: boolean;
  files: IdentityEntry[];
}

export interface IdentityFile {
  path: string;
  content: string;
  sha256: string;
}

export type SyncReport = Record<
  | "created"
  | "updated"
  | "skipped"
  | "orphaned"
  | "duplicates"
  | "rejected"
  | "errors"
  | "pruned"
  | "repaired",
  string[]
>;

export interface AgentKeyInfo {
  name: string;
  default_domain: string;
  allowed_domains: string[];
  is_active: boolean;
  created_at: string;
  last_used_at: string | null;
}
