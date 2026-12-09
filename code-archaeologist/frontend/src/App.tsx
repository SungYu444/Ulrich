import { Route, Routes } from 'react-router-dom'
import { SystemStatus } from './components/SystemStatus'

export default function App() {
  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-3">
        <h1 className="text-lg font-semibold">Developer Knowledge Archaeologist</h1>
        <SystemStatus />
      </header>
      <main className="p-6">
        <Routes>
          <Route path="*" element={<p>Explain why code exists, with evidence.</p>} />
        </Routes>
      </main>
    </div>
  )
}
