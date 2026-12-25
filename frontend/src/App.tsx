import { Navigate, NavLink, Route, Routes } from 'react-router'
import CasePage from './pages/CasePage.tsx'
import ImportPage from './pages/ImportPage.tsx'
import QueuePage from './pages/QueuePage.tsx'
import ResultsPage from './pages/ResultsPage.tsx'

export default function App() {
  return (
    <>
      <header className="top">
        <strong>Payment desk</strong>
        <nav>
          <NavLink to="/cases">Review queue</NavLink>
          <NavLink to="/results">Results</NavLink>
          <NavLink to="/import">Import</NavLink>
        </nav>
        <span className="muted">All data is made up</span>
      </header>
      <main>
        <Routes>
          <Route path="/cases" element={<QueuePage />} />
          <Route path="/cases/:caseId" element={<CasePage />} />
          <Route path="/results" element={<ResultsPage />} />
          <Route path="/import" element={<ImportPage />} />
          <Route path="*" element={<Navigate to="/cases" replace />} />
        </Routes>
      </main>
    </>
  )
}
