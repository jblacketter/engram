import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";

export default function ProjectsPage() {
  const {
    data: projects,
    isLoading,
    error,
  } = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      <h2 className="text-2xl font-bold text-gray-900">Projects</h2>

      {isLoading && <p className="text-gray-500 text-sm">Loading...</p>}
      {error && <p className="text-red-500 text-sm">Error: {error.message}</p>}
      {projects?.length === 0 && (
        <p className="text-gray-500 text-sm py-8">
          No projects yet. A project appears here once a memory is tagged{" "}
          <code>domain:&lt;name&gt;</code>, for example by{" "}
          <code>/engram checkpoint</code>.
        </p>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        {projects?.map((project) => (
          <Link
            key={project.domain}
            to={`/projects/${encodeURIComponent(project.domain)}`}
            className="block bg-white rounded-lg border border-gray-200 p-4 space-y-3 hover:border-blue-400"
          >
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="font-medium text-gray-900 break-all">
                {project.domain}
              </h3>
              <span className="shrink-0 text-xs text-gray-500">
                Active {new Date(project.last_activity).toLocaleDateString()}
              </span>
            </div>
            <p className="text-sm text-gray-700 whitespace-pre-wrap line-clamp-6">
              {project.status?.content ?? "No status snapshot yet."}
            </p>
            <p className="text-xs text-gray-500">
              Memories: {project.memory_count}, checkpoints:{" "}
              {project.checkpoint_count}
            </p>
          </Link>
        ))}
      </div>
    </div>
  );
}
