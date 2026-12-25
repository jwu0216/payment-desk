import { useState } from 'react'
import { Link } from 'react-router'
import { importFile, runRules, type ImportSummary, type RunSummary } from '../api.ts'

export default function ImportPage() {
  const [result, setResult] = useState<RunSummary>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function run() {
    setBusy(true)
    setError('')
    try {
      setResult(await runRules())
    } catch (problem) {
      setError((problem as Error).message)
    }
    setBusy(false)
  }

  return (
    <>
      <h1>Import</h1>
      <p>Choose a CSV or Excel file for each side. A file is saved only if every row is good.</p>
      <div className="two">
        <FileCard kind="company" title="1. Company records" />
        <FileCard kind="bank" title="2. Bank statement" />
      </div>
      <section>
        <h2>3. Match the records</h2>
        <button className="primary" disabled={busy} onClick={run}>
          {busy ? 'Matching...' : 'Run the matching rules'}
        </button>
        {error && <p role="alert" className="error">{error}</p>}
        {result && (
          <div role="status">
            <ul>
              <li>{result.automatic} matched automatically</li>
              <li>{result.spot_checks} of those chosen at random for a person to check</li>
              <li>{result.suggested} suggested matches to review</li>
              <li>{result.unmatched_payments} payments without a match</li>
              <li>{result.unmatched_bank_lines} bank lines without a match</li>
              <li>{result.returned_payments} payments that may have been returned</li>
            </ul>
            <Link to="/cases">Open the review queue</Link>
          </div>
        )}
      </section>
    </>
  )
}

function FileCard({ kind, title }: { kind: 'company' | 'bank'; title: string }) {
  const [result, setResult] = useState<ImportSummary>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function upload(input: HTMLInputElement) {
    const file = input.files?.[0]
    if (!file) return
    setBusy(true)
    setError('')
    setResult(undefined)
    try {
      setResult(await importFile(kind, file))
    } catch (problem) {
      setError((problem as Error).message)
    }
    setBusy(false)
    input.value = '' // so the same file can be chosen again after it is fixed
  }

  return (
    <section>
      <h2>{title}</h2>
      <input
        type="file"
        accept=".csv,.xlsx"
        aria-label={title}
        disabled={busy}
        onChange={(e) => upload(e.target)}
      />
      {busy && <p className="muted">Checking the file...</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {result?.status === 'loaded' && (
        <p role="status" className="done">Loaded {result.row_count} rows.</p>
      )}
      {result?.status === 'refused' && (
        <div role="alert">
          <p className="error">Nothing was loaded. Fix these problems and try again.</p>
          <table className="list">
            <thead><tr><th>Row</th><th>Column</th><th>Problem</th></tr></thead>
            <tbody>
              {result.errors.map((row, i) => (
                <tr key={i}>
                  <td>{row.row_number ?? 'File'}</td>
                  <td>{row.column ?? ''}</td>
                  <td>{row.problem}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
