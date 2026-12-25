import { useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useBlocker } from "react-router-dom";
import { api } from "../api/client";
import IdentityEditor from "../components/IdentityEditor";
import type { IdentityState, SyncReport } from "../types";

const STATE_LABELS: Record<IdentityState, string> = {
  synced: "Synced",
  changed: "Changed since sync",
  not_synced: "Not synced",
  duplicate: "Duplicate records",
  rejected: "Cannot be used",
  linked: "Symlink, not opened",
};

const NEW_FILE_KINDS = {
  context: { label: "Context topic", slug: /^[a-z0-9_-]+$/ },
  projects: { label: "Project", slug: /^[a-z0-9-]+$/ },
};
type NewFileKind = keyof typeof NEW_FILE_KINDS;

const DISCARD_PROMPT = "Discard your unsaved changes?";

export default function IdentityPage() {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<{
    path: string;
    isNew: boolean;
  } | null>(null);
  const [dirty, setDirty] = useState(false);
  const onDirtyChange = useCallback((value: boolean) => setDirty(value), []);

  const {
    data: overview,
    error,
    refetch: recheck,
  } = useQuery({
    queryKey: ["identity"],
    queryFn: api.getIdentity,
    staleTime: 0,
  });

  const file = useQuery({
    queryKey: ["identity-file", selected?.path],
    queryFn: () => api.getIdentityFile(selected!.path),
    enabled: selected !== null && !selected.isNew,
    // Always read the current file when opening it, and never behind an edit.
    gcTime: 0,
    staleTime: Infinity,
  });

  const sync = useMutation({
    mutationFn: api.syncIdentity,
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["identity"] }),
  });

  useUnsavedChangesGuard(dirty);

  const open = (path: string, isNew = false) => {
    if (path === selected?.path) return;
    if (dirty && !window.confirm(DISCARD_PROMPT)) return;
    setSelected({ path, isNew });
  };

  const paths = overview?.files.map((f) => f.path) ?? [];

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <h2 className="text-2xl font-bold text-gray-900">Identity</h2>
          <p className="text-sm text-gray-600">
            What agents are told about you. They treat identity.md as your
            instructions.
          </p>
        </div>
        {overview?.exists && (
          <div className="text-right space-y-1">
            <button
              onClick={() => sync.mutate()}
              disabled={sync.isPending}
              className="px-4 py-2 rounded-lg border border-gray-300 bg-white text-sm hover:bg-gray-50 disabled:opacity-50"
            >
              {sync.isPending ? "Syncing..." : "Sync to search"}
            </button>
            <p className="text-xs text-gray-500">
              Makes saved files searchable.
            </p>
          </div>
        )}
      </div>

      {error && <p className="text-red-500 text-sm">Error: {error.message}</p>}
      {sync.error && (
        <p role="alert" className="text-red-600 text-sm">
          Sync did not run: {sync.error.message}
        </p>
      )}
      {sync.data && <SyncSummary report={sync.data} />}

      {overview && !overview.exists && !selected && (
        <p className="text-sm text-gray-600">
          No identity directory yet. Create it with{" "}
          <code>manage.py init_identity</code>.
        </p>
      )}
      {overview && !overview.exists && selected && (
        <div
          role="alert"
          className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900 space-y-2"
        >
          <p>
            The identity directory is unavailable, so nothing can be saved. Your
            text is kept below: copy it, or save it once the directory is back.
          </p>
          <button onClick={() => recheck()} className="underline">
            Check again
          </button>
        </div>
      )}
      {overview?.exists && !overview.writable && (
        <p className="rounded-lg bg-gray-100 p-3 text-sm text-gray-700">
          Read-only here: the server cannot write to the identity directory.
          Edit the files on the host instead.
        </p>
      )}
      {overview?.writable && !overview.in_git && (
        <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          This directory is not in a git repository, so saved edits have no
          history to go back to.
        </p>
      )}

      {/* An open editor stays mounted while the directory is unavailable:
          unmounting it would silently drop the draft. */}
      {overview && (overview.exists || selected) && (
        <div className="grid gap-6 lg:grid-cols-[16rem_1fr]">
          <div className="space-y-4">
            <ul className="space-y-1">
              {overview.files.map((entry) => {
                const openable =
                  entry.state !== "linked" && entry.state !== "rejected";
                return (
                  <li key={entry.path}>
                    <button
                      onClick={() => open(entry.path)}
                      disabled={!openable}
                      aria-current={entry.path === selected?.path}
                      className={`w-full rounded-lg px-3 py-2 text-left text-sm disabled:text-gray-400 ${
                        entry.path === selected?.path
                          ? "bg-blue-50 text-blue-700"
                          : "text-gray-800 enabled:hover:bg-gray-100"
                      }`}
                    >
                      <span className="block break-all">{entry.path}</span>
                      <span className="block text-xs text-gray-500">
                        {STATE_LABELS[entry.state]}
                        {entry.reason && `: ${entry.reason}`}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
            {overview.writable && (
              <>
                {!paths.includes("identity.md") && (
                  <button
                    onClick={() => open("identity.md", true)}
                    className="text-sm text-blue-600 hover:text-blue-800"
                  >
                    Create identity.md
                  </button>
                )}
                <NewFileForm
                  existing={paths}
                  onCreate={(path) => open(path, true)}
                />
              </>
            )}
          </div>

          <div>
            {!selected && (
              <p className="text-sm text-gray-500">
                Choose a file to {overview.writable ? "edit" : "view"}.
              </p>
            )}
            {file.error && (
              <p className="text-red-500 text-sm">
                Error: {file.error.message}
              </p>
            )}
            {selected && (selected.isNew || file.data) && (
              <IdentityEditor
                key={selected.path}
                path={selected.path}
                initial={
                  selected.isNew ? { content: "", sha256: null } : file.data!
                }
                writable={overview.writable}
                onDirtyChange={onDirtyChange}
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function useUnsavedChangesGuard(dirty: boolean) {
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (blocker.state !== "blocked") return;
    if (window.confirm(DISCARD_PROMPT)) blocker.proceed();
    else blocker.reset();
  }, [blocker]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
}

function NewFileForm({
  existing,
  onCreate,
}: {
  existing: string[];
  onCreate: (path: string) => void;
}) {
  const [kind, setKind] = useState<NewFileKind>("context");
  const [slug, setSlug] = useState("");
  const path = `${kind}/${slug}.md`;
  const valid = NEW_FILE_KINDS[kind].slug.test(slug);
  const taken = existing.includes(path);

  return (
    <form
      className="space-y-2 border-t border-gray-200 pt-4"
      onSubmit={(e) => {
        e.preventDefault();
        onCreate(path);
        setSlug("");
      }}
    >
      <p className="text-sm font-medium text-gray-700">New file</p>
      <select
        aria-label="Kind"
        value={kind}
        onChange={(e) => setKind(e.target.value as NewFileKind)}
        className="w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm"
      >
        {Object.entries(NEW_FILE_KINDS).map(([value, { label }]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <input
        aria-label="Name"
        value={slug}
        onChange={(e) => setSlug(e.target.value)}
        placeholder="name"
        className="w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm"
      />
      {slug && !valid && (
        <p className="text-xs text-red-600">
          Use lowercase letters, digits and hyphens
          {kind === "context" && ", or underscores"}.
        </p>
      )}
      {taken && <p className="text-xs text-red-600">{path} already exists.</p>}
      <button
        type="submit"
        disabled={!valid || taken}
        className="px-3 py-1.5 rounded-lg border border-gray-300 bg-white text-sm disabled:opacity-50"
      >
        Start writing
      </button>
    </form>
  );
}

function SyncSummary({ report }: { report: SyncReport }) {
  const problems = [
    ...report.errors,
    ...report.rejected,
    ...report.duplicates,
  ];
  return (
    <div role="status" className="text-sm text-gray-700 space-y-1">
      <p>
        {report.errors.length > 0 ? "Sync finished with errors" : "Synced"}:{" "}
        {report.created.length} added, {report.updated.length} updated,{" "}
        {report.skipped.length} unchanged.
      </p>
      {problems.map((problem) => (
        <p key={problem} className="text-red-600">
          {problem}
        </p>
      ))}
      {report.orphaned.length > 0 && (
        <p>
          {report.orphaned.length} synced record(s) no longer have a file.
          Remove them with <code>manage.py sync_identity --prune</code>.
        </p>
      )}
    </div>
  );
}
