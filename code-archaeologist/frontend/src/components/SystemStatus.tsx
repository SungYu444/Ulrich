import { useQuery } from '@tanstack/react-query'
import { getReady } from '../api/http'

export function SystemStatus() {
  const { data, isLoading, isError } = useQuery({ queryKey: ['ready'], queryFn: getReady, refetchInterval: 15000 })
  let label = 'Checking backend…'
  let tone = 'border-[var(--rule)] text-[var(--secondary)]'
  if (isError) {
    label = 'Backend unreachable'
    tone = 'border-[rgba(195,77,60,.4)] text-[var(--signal)]'
  } else if (!isLoading && data) {
    label = data.status === 'ready' ? 'Backend ready' : 'Database unavailable'
    tone = data.status === 'ready' ? 'border-[rgba(115,118,109,.4)] text-[var(--ink)]' : 'border-[rgba(154,118,98,.45)] text-[#6d5344]'
  }
  return (
    <span role="status" className={`inline-flex items-center border px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.04em] ${tone}`}>
      {label}
    </span>
  )
}
