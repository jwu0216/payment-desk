import type { BankRecord, PaymentRecord } from '../api.ts'
import { daysBetween, markDifferences, money } from '../format.ts'

type Props = { payments: PaymentRecord[]; bankLines: BankRecord[] }

/** Company records and bank lines side by side, with the differences marked. */
export default function RecordTable({ payments, bankLines }: Props) {
  const first = payments[0]
  const oneDate = payments.every((payment) => payment.date === first.date)
  const onlyLine = payments.length === 1 && bankLines.length === 1 ? bankLines[0] : undefined
  const bankTotal = bankLines.reduce((sum, line) => sum + line.amount_cents, 0)
  const companyTotal = payments.reduce((sum, payment) => sum + payment.amount_cents, 0)

  function reference(text: string, other: string | undefined) {
    if (text === '') return <mark>blank</mark>
    if (!other) return text
    return markDifferences(text, other).map((piece, i) =>
      piece.different ? <mark key={i}>{piece.text}</mark> : piece.text,
    )
  }

  function bankDate(date: string) {
    const days = first && oneDate ? daysBetween(first.date, date) : 0
    if (days === 0) return date
    const size = Math.abs(days) === 1 ? '1 day' : `${Math.abs(days)} days`
    return (
      <>
        {date} <mark>{size} {days > 0 ? 'later' : 'earlier'}</mark>
      </>
    )
  }

  return (
    <div className="scroll">
      <table className="records">
        <thead>
          <tr>
            <td />
            {payments.length > 0 && <th colSpan={payments.length}>Company records</th>}
            {bankLines.length > 0 && (
              <th colSpan={bankLines.length} className="bank">Bank statement</th>
            )}
          </tr>
          <tr>
            <th scope="row">ID</th>
            {payments.map((p) => <th key={p.payment_id}>{p.payment_id}</th>)}
            {bankLines.map((b) => <th key={b.bank_id} className="bank">{b.bank_id}</th>)}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">Reference</th>
            {payments.map((p) => (
              <td key={p.payment_id} className="code">{reference(p.reference, onlyLine?.reference)}</td>
            ))}
            {bankLines.map((b) => (
              <td key={b.bank_id} className="code bank">{reference(
                  b.reference,
                  (payments.find((p) => p.reference === b.reference) ?? first)?.reference,
                )}</td>
            ))}
          </tr>
          <tr>
            <th scope="row">Amount</th>
            {payments.map((p) => <td key={p.payment_id}>{money(p.amount_cents)}</td>)}
            {bankLines.map((b) => (
              <td key={b.bank_id} className="bank">
                {first && b.amount_cents !== first.amount_cents
                  ? <mark>{money(b.amount_cents)}</mark>
                  : money(b.amount_cents)}
              </td>
            ))}
          </tr>
          <tr>
            <th scope="row">Date</th>
            {payments.map((p) => <td key={p.payment_id}>{p.date}</td>)}
            {bankLines.map((b) => <td key={b.bank_id} className="bank">{bankDate(b.date)}</td>)}
          </tr>
          <tr>
            <th scope="row">Details</th>
            {payments.map((p) => <td key={p.payment_id}>Customer {p.customer_id}</td>)}
            {bankLines.map((b) => <td key={b.bank_id} className="bank">{b.description}</td>)}
          </tr>
        </tbody>
      </table>
      {payments.length > 1 && companyTotal === bankTotal && (
        <p>
          The company records add up to <strong>{money(companyTotal)}</strong>, the same as the bank.
        </p>
      )}
      {bankLines.length > 1 && (
        <p>
          The bank lines add up to <strong>{money(bankTotal)}</strong>.
        </p>
      )}
    </div>
  )
}
