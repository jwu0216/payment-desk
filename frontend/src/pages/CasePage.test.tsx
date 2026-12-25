import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from '../App.tsx'

const payment = {
  payment_id: 'P1', reference: 'INV-106751', customer_id: 'C1', amount_cents: 10000, date: '2026-09-01',
}
const line = {
  bank_id: 'B1', reference: 'INV-106571', amount_cents: 9750, date: '2026-09-03', description: 'WIRE',
}
const event = { action: 'opened', actor: 'system', note: 'Why.', created_at: '2026-09-04T10:00:00Z' }
const match = {
  id: 1, type: 'reference_typo', status: 'open', rule: 'reference_typo', reason: 'One typo.',
  payments: [payment], bank_lines: [line], events: [event],
}
const alone = { ...match, id: 2, type: 'unmatched_payment', rule: null, reason: null, bank_lines: [] }
const candidate = {
  case_id: 8, record_id: 'B8', reference: '', amount_cents: 10000, date: '2026-09-02',
}

// Stands in for the server: answers each address, and remembers what was sent.
let answers: Record<string, [number, unknown]>
let sent: { path: string; body: unknown }[]

beforeEach(() => {
  localStorage.clear()
  sent = []
  answers = {
    '/api/settings': [200, { demo: false, reviewer: null, notes: {} }],
    '/api/cases/1': [200, match],
    '/api/cases/2': [200, alone],
    '/api/cases/2/candidates': [200, [candidate]],
    '/api/cases': [200, { total: 0, cases: [] }],
  }
  vi.stubGlobal('fetch', async (url: string, options?: RequestInit) => {
    const path = url.split('?')[0]
    if (options?.body) sent.push({ path, body: JSON.parse(options.body as string) })
    const [status, body] = answers[path]
    return new Response(JSON.stringify(body), { status })
  })
})
afterEach(cleanup)

function open(address: string) {
  render(<MemoryRouter initialEntries={[address]}><App /></MemoryRouter>)
}

test('differences between the two sides are marked', async () => {
  open('/cases/1')
  await screen.findByText('One typo.')
  const marked = [...document.querySelectorAll('mark')].map((mark) => mark.textContent)
  expect(marked).toEqual(['75', '57', '$97.50', '2 days later'])
})

test('nothing is sent without a name and a note', async () => {
  open('/cases/1')
  const approve = await screen.findByText('Yes, they belong together')
  await userEvent.click(approve)
  expect(screen.getByRole('alert').textContent).toContain('name')
  await userEvent.type(screen.getByLabelText('Your name'), 'Amy')
  await userEvent.type(screen.getByLabelText('Note (required)'), '   ')
  await userEvent.click(approve)
  expect(screen.getByRole('alert').textContent).toContain('note')
  expect(sent).toEqual([])
})

test('approving sends the decision and goes back to an empty queue', async () => {
  answers['/api/cases/1/decision'] = [200, match]
  open('/cases/1')
  await userEvent.type(await screen.findByLabelText('Your name'), 'Amy')
  await userEvent.type(screen.getByLabelText('Note (required)'), 'Checked.')
  await userEvent.click(screen.getByText('Yes, they belong together'))
  expect((await screen.findByRole('status')).textContent).toBe('Case 1 approved.')
  expect(sent).toEqual([
    { path: '/api/cases/1/decision', body: { decision: 'approve', reviewer: 'Amy', note: 'Checked.' } },
  ])
})

test('a case someone else closed shows why, and keeps the note', async () => {
  answers['/api/cases/1/decision'] = [409, { detail: 'Case 1 is already closed.' }]
  open('/cases/1')
  await userEvent.type(await screen.findByLabelText('Your name'), 'Amy')
  await userEvent.type(screen.getByLabelText('Note (required)'), 'Checked.')
  await userEvent.click(screen.getByText('No, separate them'))
  expect((await screen.findByRole('alert')).textContent).toBe('Case 1 is already closed.')
  expect((screen.getByLabelText('Note (required)') as HTMLTextAreaElement).value).toBe('Checked.')
})

test('a payment without a match can be linked to a bank line', async () => {
  answers['/api/cases/2/link'] = [200, alone]
  open('/cases/2')
  await userEvent.click(await screen.findByLabelText('Link B8'))
  await userEvent.type(screen.getByLabelText('Your name'), 'Amy')
  await userEvent.type(screen.getByLabelText('Note (required)'), 'Same amount.')
  await userEvent.click(screen.getByText('Link selected'))
  await screen.findByText('Case 2 linked.')
  expect(sent).toEqual([
    { path: '/api/cases/2/link', body: { case_ids: [8], reviewer: 'Amy', note: 'Same amount.' } },
  ])
})

test('bills paid together show their total, and the shared reference is not marked', async () => {
  const second = { ...payment, payment_id: 'P2', reference: 'INV-2', amount_cents: 20000, date: '2026-09-02' }
  answers['/api/cases/1'] = [200, {
    ...match, type: 'combined_payment', rule: 'combined_payment', reason: 'Two bills.',
    payments: [payment, second], bank_lines: [{ ...line, reference: 'INV-2', amount_cents: 30000 }],
  }]
  open('/cases/1')
  await screen.findByText(/The company records add up to/)
  const marked = [...document.querySelectorAll('mark')].map((mark) => mark.textContent)
  expect(marked).toEqual(['$300.00'])
})

test.each([
  ['the next one', [{ id: 2 }], 'Case 2'],
  ['the first one again after the last', [], 'Case 1'],
])('after a decision, the page opens %s', async (_, casesAfterThisOne, heading) => {
  answers['/api/cases/1/decision'] = [200, match]
  const answer = fetch
  vi.stubGlobal('fetch', async (url: string, options?: RequestInit) => {
    if (!url.startsWith('/api/cases?')) return answer(url, options)
    const query = new URLSearchParams(url.split('?')[1])
    expect(query.get('type')).toBe('bank_fee') // the filters are kept
    const cases = query.get('after') === '1' ? casesAfterThisOne : [{ id: 1 }]
    return new Response(JSON.stringify({ total: 1, cases }))
  })
  open('/cases/1?type=bank_fee')
  await userEvent.type(await screen.findByLabelText('Your name'), 'Amy')
  await userEvent.type(screen.getByLabelText('Note (required)'), 'Checked.')
  await userEvent.click(screen.getByText('Yes, they belong together'))
  await screen.findByText('Case 1 approved.')
  expect(screen.getByRole('heading', { level: 1 }).textContent).toContain(heading)
})

test('a returned payment can be closed but not linked', async () => {
  answers['/api/cases/3'] = [200, {
    ...alone, id: 3, type: 'money_returned', payments: [], bank_lines: [{ ...line, amount_cents: -9750 }],
  }]
  open('/cases/3')
  await screen.findByText('Close the case')
  expect(screen.getByRole('heading', { level: 1 }).textContent).toContain('Money returned')
  expect(document.body.textContent).toContain('-$97.50')
  expect(screen.queryByText('Link selected')).toBeNull()
})

test('in the demo, the name is fixed and a note is chosen, not typed', async () => {
  answers['/api/settings'] = [200, {
    demo: true, reviewer: 'Demo visitor',
    notes: { approve: ['Same payment.'], reject: ['Different.'], link: ['Fits.'], resolve: ['None.'] },
  }]
  answers['/api/cases/1/decision'] = [200, match]
  open('/cases/1')
  const approve = await screen.findByRole('button', { name: 'Yes, they belong together' }) as HTMLButtonElement
  const reject = screen.getByRole('button', { name: 'No, separate them' }) as HTMLButtonElement
  expect(screen.getByText(/resets every night/)).toBeTruthy()
  expect(screen.queryByText('Import')).toBeNull()
  expect((screen.getByLabelText('Your name') as HTMLInputElement).readOnly).toBe(true)
  expect(approve.disabled).toBe(true)
  await userEvent.selectOptions(screen.getByLabelText('Note (required)'), 'Same payment.')
  expect(reject.disabled).toBe(true) // that note belongs to the other answer
  await userEvent.click(approve)
  await screen.findByText('Case 1 approved.')
  expect(sent[0].body).toEqual({ decision: 'approve', reviewer: 'Demo visitor', note: 'Same payment.' })
  expect(localStorage.length).toBe(0)
})
