import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { findNextCase, getCase } from '../api.ts'
import DecisionForm from '../components/DecisionForm.tsx'
import RecordTable from '../components/RecordTable.tsx'
import { caseType } from '../format.ts'
import { useLoad } from '../useLoad.ts'

export default function CasePage() {
  const { caseId = '' } = useParams()
  const [filters] = useSearchParams()
  const navigate = useNavigate()
  const message = useLocation().state?.message as string | undefined
  const { data: item, error } = useLoad(`case ${caseId}`, () => getCase(caseId))
  const backToQueue = `/cases?${filters}`

  async function goToNext(done: string) {
    const next = await findNextCase(item!.id, filters).catch(() => undefined)
    navigate(next ? `/cases/${next.id}?${filters}` : backToQueue, { state: { message: done } })
  }

  return (
    <>
      <p><Link to={backToQueue}>Back to the queue</Link></p>
      {message && <p role="status" className="done">{message}</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {!item && !error && <p className="muted">Loading...</p>}
      {item && (
        <>
          <h1>Case {item.id}: {caseType(item.type)}</h1>
          <p className="reason">{item.reason ?? item.events[0].note}</p>
          <RecordTable payments={item.payments} bankLines={item.bank_lines} />
          {item.status === 'open' ? (
            // The key gives every case a fresh form, so a note can't carry over.
            <DecisionForm key={item.id} item={item} onDecided={goToNext} />
          ) : (
            <p><strong>This case is closed.</strong></p>
          )}
          <section>
            <h2>History</h2>
            <ol className="history">
              {item.events.map((event, i) => (
                <li key={i}>
                  <strong>{event.action}</strong> by {event.actor},{' '}
                  {new Date(event.created_at).toLocaleString('en-CA')}
                  <br />
                  {event.note}
                </li>
              ))}
            </ol>
          </section>
        </>
      )}
    </>
  )
}
