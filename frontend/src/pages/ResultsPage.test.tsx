import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import App from '../App.tsx'

afterEach(cleanup)

function open(summary: object) {
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify(summary)))
  render(<MemoryRouter initialEntries={['/results']}><App /></MemoryRouter>)
}

test('the share of automatic matches counts company payments only', async () => {
  open({
    results: [
      { side: 'company', result: 'automatic', records: 3, amount_cents: 300 },
      { side: 'company', result: 'waiting', records: 1, amount_cents: 12345 },
      { side: 'bank', result: 'automatic', records: 3, amount_cents: 300 },
    ],
    open_cases: [{ type: 'bank_fee', cases: 1, amount_cents: 12345, oldest: '2026-09-01' }],
    spot_checks: { checked: 2, wrong: 0, waiting: 1 },
  })
  expect(await screen.findByText('75.0%')).toBeTruthy()
  expect(screen.getByText('3 of 4')).toBeTruthy()
  expect(screen.getByText('2 checked, 1 waiting')).toBeTruthy()
  expect(screen.getByText('Bank fee').getAttribute('href')).toBe('/cases?type=bank_fee')
})

test('an empty database points to the import page', async () => {
  open({ results: [], open_cases: [], spot_checks: { checked: 0, wrong: 0, waiting: 0 } })
  expect(await screen.findByText('Import two files first.')).toBeTruthy()
})
