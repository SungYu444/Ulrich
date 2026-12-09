import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'

/** Repository picker bound to a value; shows only repositories that have been indexed. */
export function RepoSelect({ value, onChange, id = 'repo-select' }: { value: string; onChange: (id: string) => void; id?: string }) {
  const q = useQuery({ queryKey: ['repositories'], queryFn: api.repositories })
  const repos = (q.data ?? []).filter((r) => r.snapshot_commit_sha)
  return (
    <div>
      <label htmlFor={id} className="label">Repository</label>
      <select id={id} className="input" value={value} onChange={(e) => onChange(e.target.value)} required disabled={q.isLoading}>
        <option value="">{q.isLoading ? 'Loading…' : repos.length ? 'Select a repository' : 'No indexed repositories'}</option>
        {repos.map((r) => (
          <option key={r.id} value={r.id}>{r.name}</option>
        ))}
      </select>
    </div>
  )
}
