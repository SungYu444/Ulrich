import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { api } from '../api/client'
import type { Repository } from '../api/types'
import { RepoTabs } from './Layout'
import { ErrorState, JobBadge, PageHeader, Spinner } from './ui'
import { shortSha } from '../lib/format'

function useRepository(id: string) {
  return useQuery({ queryKey: ['repository', id], queryFn: () => api.repository(id) })
}

/** Loads the repository, renders its header and tabs, and passes it to children once loaded. */
export function RepoShell({ id, title, children }: { id: string; title?: ReactNode; children: (repo: Repository) => ReactNode }) {
  const q = useRepository(id)
  if (q.isLoading) return <Spinner label="Loading repository…" />
  if (q.isError) return <ErrorState error={q.error} title="Could not load repository" onRetry={() => void q.refetch()} />
  const repo = q.data!
  return (
    <>
      <PageHeader
        title={title ?? repo.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs">{repo.local_path}</span>
            {repo.snapshot_commit_sha && (
              <span className="text-xs">
                indexed {repo.snapshot_branch} @ <span className="font-mono">{shortSha(repo.snapshot_commit_sha)}</span>
              </span>
            )}
            {repo.github_owner && <span className="text-xs">GitHub: {repo.github_owner}/{repo.github_repo}</span>}
            <JobBadge job={repo.latest_job} />
          </span>
        }
      />
      <RepoTabs id={repo.id} />
      {!repo.snapshot_commit_sha && (
        <p className="mb-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          This repository has not been indexed successfully yet. Start indexing from the dashboard.
        </p>
      )}
      {children(repo)}
    </>
  )
}
