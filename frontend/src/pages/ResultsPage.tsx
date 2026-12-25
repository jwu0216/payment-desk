import { Link } from 'react-router'
import { EXPORT_URL, getSummary, type Summary } from '../api.ts'
import { caseType, money } from '../format.ts'
import { useLoad } from '../useLoad.ts'

const RESULTS = [
  ['automatic', 'Matched automatically'],
  ['reviewed', 'Matched by a person'],
  ['duplicate', 'Recorded twice'],
  ['money_out', 'Money going out'],
  ['closed', 'Closed without a match'],
  ['waiting', 'Waiting'],
] as const

export default function ResultsPage() {
  const { data, error } = useLoad('summary', getSummary)

  if (error) return <p role="alert" className="error">{error}</p>
  if (!data) return <p className="muted">Loading...</p>
  if (data.results.length === 0) {
    return <p>Nothing to show yet. <Link to="/import">Import two files first.</Link></p>
  }

  return (
    <>
      <div className="titlerow">
        <h1>Results</h1>
        <a href={EXPORT_URL} download>Download as Excel</a>
      </div>
      <Figures data={data} />
      <OpenCases data={data} />
      <AllRecords data={data} />
    </>
  )
}

function find(data: Summary, side: string, result: string) {
  const row = data.results.find((item) => item.side === side && item.result === result)
  return row ?? { records: 0, amount_cents: 0 }
}

function Figures({ data }: { data: Summary }) {
  const payments = data.results
    .filter((row) => row.side === 'company')
    .reduce((sum, row) => sum + row.records, 0)
  const automatic = find(data, 'company', 'automatic').records
  const waiting = find(data, 'company', 'waiting')
  const { checked, wrong, waiting: unchecked } = data.spot_checks

  return (
    <dl className="figures">
      <div>
        <dt>Payments matched automatically</dt>
        <dd>
          <strong>{payments ? `${((automatic / payments) * 100).toFixed(1)}%` : 'None yet'}</strong>
          {automatic} of {payments}
        </dd>
      </div>
      <div>
        <dt>Company payments still waiting</dt>
        <dd>
          <strong>{money(waiting.amount_cents)}</strong>
          {waiting.records} payments
        </dd>
      </div>
      <div>
        <dt>Wrong matches found by spot checks</dt>
        <dd>
          <strong>{checked ? wrong : 'None checked yet'}</strong>
          {checked} checked, {unchecked} waiting
        </dd>
      </div>
    </dl>
  )
}

function OpenCases({ data }: { data: Summary }) {
  const most = Math.max(...data.open_cases.map((row) => row.cases))
  return (
    <section>
      <h2>Open cases by type</h2>
      {data.open_cases.length === 0 && <p>No open cases.</p>}
      {data.open_cases.length > 0 && (
        <div className="scroll">
          <table className="list">
            <thead>
              <tr>
                <th>Type</th>
                <th className="number">Cases</th>
                <td className="barcell" />
                <th className="number">Amount</th>
                <th>Oldest</th>
              </tr>
            </thead>
            <tbody>
              {data.open_cases.map((row) => (
                <tr key={row.type}>
                  <td><Link to={`/cases?type=${row.type}`}>{caseType(row.type)}</Link></td>
                  <td className="number">{row.cases}</td>
                  <td className="barcell">
                    {/* The number is in the cell before it, so this is only for the eye. */}
                    <div className="bar" style={{ width: `${(row.cases / most) * 100}%` }} aria-hidden />
                  </td>
                  <td className="number">{money(row.amount_cents)}</td>
                  <td>{row.oldest}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function AllRecords({ data }: { data: Summary }) {
  return (
    <section>
      <h2>Every record</h2>
      <div className="scroll">
        <table className="list">
          <thead>
            <tr>
              <th>Result</th>
              <th className="number">Company records</th>
              <th className="number">Amount</th>
              <th className="number">Bank lines</th>
              <th className="number">Amount</th>
            </tr>
          </thead>
          <tbody>
            {RESULTS.map(([result, label]) => {
              const company = find(data, 'company', result)
              const bank = find(data, 'bank', result)
              return (
                <tr key={result}>
                  <td>{label}</td>
                  <td className="number">{company.records}</td>
                  <td className="number">{money(company.amount_cents)}</td>
                  <td className="number">{bank.records}</td>
                  <td className="number">{money(bank.amount_cents)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}
