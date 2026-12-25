import { Navigate, NavLink, Route, Routes } from 'react-router'
import { getSettings } from './api.ts'
import CasePage from './pages/CasePage.tsx'
import ImportPage from './pages/ImportPage.tsx'
import QueuePage from './pages/QueuePage.tsx'
import ResultsPage from './pages/ResultsPage.tsx'
import { NORMAL, SettingsContext } from './settings.ts'
import { useLoad } from './useLoad.ts'

export default function App() {
  const { data, error } = useLoad('settings', getSettings)
  // Wait for the answer, so the demo never shows the normal form first.
  if (!data && !error) return null
  const settings = data ?? NORMAL

  return (
    <SettingsContext value={settings}>
      <header className="top">
        <strong>Payment desk</strong>
        <nav>
          <NavLink to="/cases">Review queue</NavLink>
          <NavLink to="/results">Results</NavLink>
          {!settings.demo && <NavLink to="/import">Import</NavLink>}
        </nav>
        <span className="muted">
          {settings.demo ? 'Demo: all data is made up and resets every night' : 'All data is made up'}
        </span>
      </header>
      <main>
        <Routes>
          <Route path="/cases" element={<QueuePage />} />
          <Route path="/cases/:caseId" element={<CasePage />} />
          <Route path="/results" element={<ResultsPage />} />
          {!settings.demo && <Route path="/import" element={<ImportPage />} />}
          <Route path="*" element={<Navigate to="/cases" replace />} />
        </Routes>
      </main>
    </SettingsContext>
  )
}
