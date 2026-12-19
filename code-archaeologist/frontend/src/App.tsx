import { Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { EmptyState } from './components/ui'
import { CommitPage, CommitsPage } from './pages/CommitsPage'
import { Dashboard } from './pages/Dashboard'
import { DiscussionPage } from './pages/DiscussionPage'
import { ExplorerPage } from './pages/ExplorerPage'
import { InvestigatePage } from './pages/InvestigatePage'
import { InvestigationPage } from './pages/InvestigationPage'
import { RepoSettingsPage } from './pages/RepoSettingsPage'
import { SearchPage } from './pages/SearchPage'
import { SettingsPage } from './pages/SettingsPage'
import { TimelinePage } from './pages/TimelinePage'

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/repositories/:id" element={<ExplorerPage />} />
        <Route path="/repositories/:id/commits" element={<CommitsPage />} />
        <Route path="/repositories/:id/commits/:sha" element={<CommitPage />} />
        <Route path="/repositories/:id/pulls/:number" element={<DiscussionPage kind="pull" />} />
        <Route path="/repositories/:id/issues/:number" element={<DiscussionPage kind="issue" />} />
        <Route path="/repositories/:id/timeline" element={<TimelinePage />} />
        <Route path="/repositories/:id/settings" element={<RepoSettingsPage />} />
        <Route path="/search" element={<SearchPage />} />
        <Route path="/investigate" element={<InvestigatePage />} />
        <Route path="/investigations/:invId" element={<InvestigationPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<EmptyState title="Page not found">Use the navigation to return to the archive.</EmptyState>} />
      </Routes>
    </Layout>
  )
}