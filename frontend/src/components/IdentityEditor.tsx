import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../api/client";

/** A version of the file on disk. sha256 is null when it does not exist. */
export interface DiskVersion {
  content: string;
  sha256: string | null;
}

interface IdentityEditorProps {
  path: string;
  initial: DiskVersion;
  writable: boolean;
  onDirtyChange: (dirty: boolean) => void;
}

/** Remount (via key) to edit another file: `initial` is only read once. */
export default function IdentityEditor({
  path,
  initial,
  writable,
  onDirtyChange,
}: IdentityEditorProps) {
  const queryClient = useQueryClient();
  const [base, setBase] = useState(initial);
  const [draft, setDraft] = useState(initial.content);
  const [conflict, setConflict] = useState<DiskVersion | null>(null);

  const isNew = base.sha256 === null;
  const dirty = draft !== base.content;
  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty, onDirtyChange]);

  const save = useMutation({
    mutationFn: (version: DiskVersion) =>
      api.saveIdentityFile({
        path,
        content: version.content,
        base_sha256: version.sha256,
      }),
    onSuccess: (saved, version) => {
      setBase({ content: version.content, sha256: saved.sha256 });
      setConflict(null);
      queryClient.invalidateQueries({ queryKey: ["identity"] });
    },
    onError: async (error) => {
      if (!(error instanceof ApiError && error.code === "conflict")) return;
      try {
        setConflict(await api.getIdentityFile(path));
      } catch (readError) {
        if (readError instanceof ApiError && readError.status === 404) {
          setConflict({ content: "", sha256: null });
        }
      }
    },
  });

  const takeDiskVersion = () => {
    if (!conflict) return;
    setBase(conflict);
    setDraft(conflict.content);
    setConflict(null);
    save.reset();
  };

  return (
    <div className="space-y-3">
      <label
        htmlFor="identity-content"
        className="block text-sm font-medium text-gray-700"
      >
        {path}
        {isNew && " (new file)"}
      </label>
      <textarea
        id="identity-content"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        readOnly={!writable}
        spellCheck={false}
        rows={22}
        className="w-full rounded-lg border border-gray-300 p-3 font-mono text-sm read-only:bg-gray-50"
      />

      {!conflict && (
        <div className="flex items-center gap-3">
          {writable && (
            <button
              onClick={() =>
                save.mutate({ content: draft, sha256: base.sha256 })
              }
              disabled={save.isPending || !(dirty || isNew)}
              className="px-4 py-2 rounded-lg bg-blue-600 text-white text-sm hover:bg-blue-700 disabled:opacity-50"
            >
              {save.isPending ? "Saving..." : "Save"}
            </button>
          )}
          <span role="status" className="text-sm text-gray-600">
            {dirty
              ? "Unsaved changes"
              : save.isSuccess
                ? "Saved. Agents see it now; search sees it after a sync."
                : ""}
          </span>
        </div>
      )}
      {save.error && !conflict && (
        <p role="alert" className="text-red-600 text-sm">
          Not saved: {save.error.message}
        </p>
      )}

      {conflict && (
        <div
          role="alert"
          className="rounded-lg border border-amber-300 bg-amber-50 p-4 space-y-3"
        >
          <p className="text-sm text-amber-900">
            {conflict.sha256 === null
              ? "Not saved. This file was deleted while you were editing."
              : "Not saved. This file changed on disk while you were editing. Your draft is still above; the version on disk is:"}
          </p>
          {conflict.sha256 !== null && (
            <pre className="max-h-60 overflow-auto bg-white p-3 text-sm whitespace-pre-wrap">
              {conflict.content}
            </pre>
          )}
          <div className="flex flex-wrap gap-3">
            <button
              onClick={() =>
                save.mutate({ content: draft, sha256: conflict.sha256 })
              }
              disabled={save.isPending || !writable}
              className="px-3 py-1.5 rounded-lg border border-amber-400 text-sm text-amber-900 disabled:opacity-50"
            >
              Save my draft anyway
            </button>
            <button
              onClick={takeDiskVersion}
              disabled={save.isPending}
              className="px-3 py-1.5 rounded-lg border border-amber-400 text-sm text-amber-900 disabled:opacity-50"
            >
              Discard my draft
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
