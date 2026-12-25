import { Link, useLocation, useSearchParams } from 'react-router'
import { getCases } from '../api.ts'
import { CASE_TYPES, caseType, money } from '../format.ts'
import { useLoad } from '../useLoad.ts'

const PAGE_SIZE = 25

export default function QueuePage() {
  // The filters live in the address, so Back and a shared link both keep them.
  const [filters, setFilters] = useSearchParams()
  const message = useLocation().state?.message as string | undefined
  const page = Number(filters.get('page') ?? 1)

  const query = new URLSearchParams(filters)
  query.delete('page')
  const filtersOnly = query.toString()
  query.set('limit', String(PAGE_SIZE))
  query.set('offset', String((page - 1) * PAGE_SIZE))
  const { data, error } = useLoad(query.toString(), () => getCases(query))

  function change(name: string, value: string) {
    const next = new URLSearchParams(filters)
    if (value) next.set(name, value)
    else next.delete(name)
    if (name !== 'page') next.delete('page')
    setFilters(next)
  }

  const minimum = filters.get('min_amount_cents')
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE))

  return (
    <>
      <h1>Review queue</h1>
      {message && <p role="status" className="done">{message}</p>}
      <div className="filters">
        <label>
          Type
          <select value={filters.get('type') ?? ''} onChange={(e) => change('type', e.target.value)}>
            <option value="">All types</option>
            {Object.entries(CASE_TYPES).map(([type, label]) => (
              <option key={type} value={type}>{label}</option>
            ))}
          </select>
        </label>
        <label>
          Smallest amount ($)
          <input
            type="number"
            min="0"
            value={minimum ? Number(minimum) / 100 : ''}
            onChange={(e) =>
              change('min_amount_cents', e.target.value && String(Math.round(+e.target.value * 100)))
            }
          />
        </label>
        <label>
          Dated on or before
          <input
            type="date"
            value={filters.get('before') ?? ''}
            onChange={(e) => change('before', e.target.value)}
          />
        </label>
        <label>
          Status
          <select value={filters.get('status') ?? ''} onChange={(e) => change('status', e.target.value)}>
            <option value="">Open</option>
            <option value="closed">Closed</option>
          </select>
        </label>
      </div>

      {error && <p role="alert" className="error">{error}</p>}
      {!data && !error && <p className="muted">Loading...</p>}
      {data?.total === 0 && <p>No cases fit these filters.</p>}
      {data && data.total > 0 && (
        <>
          <p className="muted">{data.total} cases, oldest first</p>
          <table className="list">
            <thead>
              <tr><th>Case</th><th>Type</th><th className="number">Amount</th><th>Date</th></tr>
            </thead>
            <tbody>
              {data.cases.map((item) => (
                <tr key={item.id}>
                  <td><Link to={`/cases/${item.id}?${filtersOnly}`}>Case {item.id}</Link></td>
                  <td>{caseType(item.type)}</td>
                  <td className="number">{money(item.amount_cents)}</td>
                  <td>{item.date}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {pages > 1 && (
            <div className="buttons">
              <button disabled={page <= 1} onClick={() => change('page', String(page - 1))}>Previous</button>
              <span>Page {page} of {pages}</span>
              <button disabled={page >= pages} onClick={() => change('page', String(page + 1))}>Next</button>
            </div>
          )}
        </>
      )}
    </>
  )
}
