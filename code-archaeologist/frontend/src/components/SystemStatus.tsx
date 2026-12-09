import { useQuery } from '@tanstack/react-query'
import { getReady } from '../api/http'

export function SystemStatus() {
  const { data, isLoading, isError } = useQuery({ queryKey: ['ready'], queryFn: getReady, refetchInterval: 15000 })
  let label = 'Checking backend…'
  let tone = 'bg-slate-200 text-slate-700'
  if (isError) {
    label = 'Backend unreachable'
    tone = 'bg-red-100 text-red-800'
  } else if (!isLoading && data) {
    label = data.status === 'ready' ? 'Backend ready' : 'Database unavailable'
    tone = data.status === 'ready' ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'
  }
  return (
    <span role="status" className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${tone}`}>
      {label}
    </span>
  )
}
