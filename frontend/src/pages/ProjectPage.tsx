import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";

export default function ProjectPage() {
  const { domain = "" } = useParams();
  const {
    data: project,
    isLoading,
    error,
  } = useQuery({
    queryKey: ["projects", domain],
    queryFn: () => api.getProject(domain),
  });

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <Link to="/" className="text-sm text-blue-600 hover:text-blue-800">
          All projects
        </Link>
        <h2 className="text-2xl font-bold text-gray-900 break-all">{domain}</h2>
      </div>

      {isLoading && <p className="text-gray-500 text-sm">Loading...</p>}
      {error && <p className="text-red-500 text-sm">Error: {error.message}</p>}

      {project && (
        <>
          <section className="bg-white rounded-lg border border-gray-200 p-4 space-y-3">
            <h3 className="text-sm font-medium text-gray-700">
              Current status
            </h3>
            {project.status ? (
              <>
                <pre className="text-sm text-gray-800 whitespace-pre-wrap font-sans">
                  {project.status.content}
                </pre>
                <p className="text-xs text-gray-500">
                  Recorded{" "}
                  {new Date(project.status.created_at).toLocaleString()}
                </p>
              </>
            ) : (
              <p className="text-sm text-gray-500">No status snapshot yet.</p>
            )}
          </section>

          <section className="space-y-3">
            <h3 className="text-sm font-medium text-gray-700">
              Checkpoints{" "}
              {project.checkpoint_count > project.checkpoints.length &&
                `(newest ${project.checkpoints.length} of ${project.checkpoint_count})`}
            </h3>
            {project.checkpoints.length === 0 && (
              <p className="text-sm text-gray-500">No checkpoints yet.</p>
            )}
            <ol className="border-l border-gray-300 pl-4 space-y-4">
              {project.checkpoints.map((checkpoint) => (
                <li key={checkpoint.id}>
                  <p className="text-xs text-gray-500">
                    {new Date(checkpoint.created_at).toLocaleString()}
                  </p>
                  <pre className="text-sm text-gray-800 whitespace-pre-wrap font-sans">
                    {checkpoint.content}
                  </pre>
                </li>
              ))}
            </ol>
          </section>
        </>
      )}
    </div>
  );
}
