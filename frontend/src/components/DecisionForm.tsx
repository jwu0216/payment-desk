import { useState } from 'react'
import { decide, getCandidates, link, type CaseDetail } from '../api.ts'
import { money } from '../format.ts'
import { useLoad } from '../useLoad.ts'

type Props = { item: CaseDetail; onDecided: (message: string) => void }

const NAME_KEY = 'reviewer'

/** The note, the reviewer's name and the buttons that close a case. */
export default function DecisionForm({ item, onDecided }: Props) {
  const [name, setName] = useState(() => localStorage.getItem(NAME_KEY) ?? '')
  const [note, setNote] = useState('')
  const [chosen, setChosen] = useState<number[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const hasMatch = item.rule !== null
  const canLink = !hasMatch && item.type !== 'money_returned'

  async function submit(send: () => Promise<unknown>, done: string) {
    if (!name.trim()) return setError('Enter your name first.')
    if (!note.trim()) return setError('Write a note first. It explains your decision later.')
    setBusy(true)
    setError('')
    localStorage.setItem(NAME_KEY, name.trim())
    try {
      await send()
    } catch (problem) {
      setError((problem as Error).message)
      setBusy(false)
      return
    }
    onDecided(`Case ${item.id} ${done}.`)
  }

  return (
    <section className="decision">
      <h2>Your decision</h2>
      {item.type === 'recorded_twice' && (
        <p>If you say yes, the first record is kept and the others count as duplicates.</p>
      )}
      {canLink && <Candidates item={item} chosen={chosen} onChange={setChosen} />}
      <label>
        Your name
        <input value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />
      </label>
      <label>
        Note (required)
        <textarea
          value={note}
          rows={3}
          maxLength={2000}
          placeholder="What did you check, and what did you find?"
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      {error && <p role="alert" className="error">{error}</p>}
      <div className="buttons">
        {hasMatch ? (
          <>
            <button
              className="primary"
              disabled={busy}
              onClick={() => submit(() => decide(item.id, 'approve', name, note), 'approved')}
            >
              {item.type === 'recorded_twice' ? 'Yes, recorded twice' : 'Yes, they belong together'}
            </button>
            <button
              disabled={busy}
              onClick={() => submit(() => decide(item.id, 'reject', name, note), 'rejected')}
            >
              No, separate them
            </button>
          </>
        ) : (
          <>
            {canLink && (
              <button
                className="primary"
                disabled={busy || chosen.length === 0}
                onClick={() => submit(() => link(item.id, chosen, name, note), 'linked')}
              >
                Link selected
              </button>
            )}
            <button
              className={canLink ? undefined : 'primary'}
              disabled={busy}
              onClick={() => submit(() => decide(item.id, 'resolve', name, note), 'closed')}
            >
              {canLink ? 'Close without a match' : 'Close the case'}
            </button>
          </>
        )}
      </div>
    </section>
  )
}

type CandidateProps = {
  item: CaseDetail
  chosen: number[]
  onChange: (chosen: number[]) => void
}

/** Waiting records from the other side. The reviewer can tick one or more. */
function Candidates({ item, chosen, onChange }: CandidateProps) {
  const { data, error } = useLoad(`candidates ${item.id}`, () => getCandidates(item.id))
  const amount = (item.payments[0] ?? item.bank_lines[0]).amount_cents

  if (error) return <p role="alert" className="error">{error}</p>
  if (!data) return <p className="muted">Looking for possible matches...</p>
  if (data.length === 0) return <p className="muted">No other records are waiting for a match.</p>

  function toggle(id: number) {
    onChange(chosen.includes(id) ? chosen.filter((other) => other !== id) : [...chosen, id])
  }

  return (
    <fieldset>
      <legend>Records that might belong with it, closest amount first</legend>
      <table className="list">
        <thead>
          <tr><th>Link</th><th>ID</th><th>Reference</th><th className="number">Amount</th><th>Date</th></tr>
        </thead>
        <tbody>
          {data.map((row) => (
            <tr key={row.case_id}>
              <td>
                <input
                  type="checkbox"
                  aria-label={`Link ${row.record_id}`}
                  checked={chosen.includes(row.case_id)}
                  onChange={() => toggle(row.case_id)}
                />
              </td>
              <td>{row.record_id}</td>
              <td className="code">{row.reference || <span className="muted">blank</span>}</td>
              <td className="number">
                {money(row.amount_cents)}
                {row.amount_cents === amount && <span className="same"> same</span>}
              </td>
              <td>{row.date}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </fieldset>
  )
}
