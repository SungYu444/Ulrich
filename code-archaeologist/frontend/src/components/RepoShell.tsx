import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { api } from '../api/client'
import type { Repository } from '../api/types'
import { RepoTabs } from './Layout'
import { PathText } from './PathText'
import { ErrorState, JobBadge, PageHeader, Spinner } from './ui'
import { shortSha } from '../lib/format'

function useRepository(id: string) {
  return useQuery({ queryKey: ['repository', id], queryFn: () => api.repository(id) })
}

function repoKicker(pathname: string): string {
  if (pathname.includes('/commits')) return 'Archive / Commits'
  if (pathname.includes('/timeline')) return 'Archive / Timeline'
  if (pathname.includes('/settings')) return 'Archive / Repository settings'
  if (pathname.includes('/pulls/') || pathname.includes('/issues/')) return 'Archive / Discussion'
  return 'Archive / Explorer'
}

/** Loads the repository, renders its header and tabs, and passes it to children once loaded. */
export function RepoShell({ id, title, children }: { id: string; title?: ReactNode; children: (repo: Repository) => ReactNode }) {
  const q = useRepository(id)
  const { pathname } = useLocation()
  if (q.isLoading) return <Spinner label="Loading repository…" />
  if (q.isError) return <ErrorState error={q.error} title="Could not load repository" onRetry={() => void q.refetch()} />
  const repo = q.data!
  return (
    <>
      <PageHeader
        kicker={repoKicker(pathname)}
        title={title ?? repo.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <PathText value={repo.local_path} className="font-mono text-xs" />
            {repo.snapshot_commit_sha && (
              <span className="meta">
                indexed {repo.snapshot_branch} @ <span className="font-mono">{shortSha(repo.snapshot_commit_sha)}</span>
              </span>
            )}
            {repo.github_owner && <span className="meta">GitHub: {repo.github_owner}/{repo.github_repo}</span>}
            <JobBadge job={repo.latest_job} />
          </span>
        }
      />
      <RepoTabs id={repo.id} />
      {!repo.snapshot_commit_sha && (
        <p className="mb-4 border border-[rgba(154,118,98,.4)] bg-[rgba(154,118,98,.08)] p-3 text-sm text-[var(--ink)]">
          This repository has not been indexed successfully yet. Start indexing from the dashboard.
        </p>
      )}
      {children(repo)}
    </>
  )
}
