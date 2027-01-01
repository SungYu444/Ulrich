import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { SystemStatus } from './SystemStatus'

const NAV = [
  { to: '/', label: 'Dashboard', end: true },
  { to: '/search', label: 'Search' },
  { to: '/investigate', label: 'Investigate' },
  { to: '/settings', label: 'Settings' },
]

export function Layout({ children }: { children: ReactNode }) {
  return (
    <div className="site-shell min-h-screen">
      <div className="site-atmosphere" aria-hidden="true" />
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:border focus:border-[var(--rule)] focus:bg-[var(--paper)] focus:px-3 focus:py-2">
        Skip to main content
      </a>
      <header className="app-header">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-2 lg:flex-nowrap lg:gap-x-6">
          <NavLink to="/" className="brand-line w-full sm:w-auto sm:shrink-0">
            <span className="brand-mark shrink-0" aria-hidden="true">
              <img src="/favicon.svg" alt="" className="h-4 w-4" />
            </span>
            <span className="whitespace-nowrap">Ulrich / Knowledge Archaeologist</span>
          </NavLink>
          <div className="ml-auto shrink-0 lg:order-3">
            <SystemStatus />
          </div>
          <nav aria-label="Primary" className="order-3 w-full lg:order-none lg:w-auto">
            <ul className="flex gap-1 overflow-x-auto">
              {NAV.map((n) => (
                <li key={n.to}>
                  <NavLink
                    to={n.to}
                    end={n.end}
                    className={({ isActive }) => `nav-link ${isActive ? 'nav-link-active' : ''}`}
                  >
                    {n.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
        </div>
      </header>
      <main id="main" tabIndex={-1} className="site-main mx-auto max-w-[1600px] px-4 focus:outline-none">
        {children}
      </main>
      <footer className="site-footer">
        <div className="footer-row mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2">
          <span className="kicker">Archive / excavation log</span>
          <pre className="ascii-rule" aria-hidden="true">~~~~ :::: ==== ####  ·  trench / catalog</pre>
          <span className="kicker">Evidence before explanation</span>
        </div>
      </footer>
    </div>
  )
}

const REPO_TABS = [
  { to: '', label: 'Explorer', end: true },
  { to: 'commits', label: 'Commits' },
  { to: 'timeline', label: 'Timeline' },
  { to: 'settings', label: 'Repository settings' },
]

export function RepoTabs({ id }: { id: string }) {
  return (
    <nav aria-label="Repository" className="mb-4 border-b border-[var(--rule)]">
      <ul className="-mb-px flex flex-wrap gap-x-1">
        {REPO_TABS.map((t) => (
          <li key={t.label}>
            <NavLink
              to={`/repositories/${id}${t.to ? `/${t.to}` : ''}`}
              end={t.end}
              className={({ isActive }) => `repo-tab ${isActive ? 'repo-tab-active' : ''}`}
            >
              {t.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}
