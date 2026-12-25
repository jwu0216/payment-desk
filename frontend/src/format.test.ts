import { expect, test } from 'vitest'
import { daysBetween, markDifferences, money } from './format.ts'
import { nextCase } from './queue.ts'

test('money is shown in dollars', () => {
  expect(money(123450)).toBe('$1,234.50')
  expect(money(5)).toBe('$0.05')
})

test('days are counted across a clock change and a month end', () => {
  expect(daysBetween('2026-09-01', '2026-09-04')).toBe(3)
  expect(daysBetween('2026-10-31', '2026-11-02')).toBe(2)
  expect(daysBetween('2026-09-04', '2026-09-01')).toBe(-3)
})

test('only the swapped digits are marked', () => {
  expect(markDifferences('INV-106571', 'INV-106751')).toEqual([
    { text: 'INV-106', different: false },
    { text: '57', different: true },
    { text: '1', different: false },
  ])
})

test('everything is marked when the lengths differ', () => {
  expect(markDifferences('INV-1', 'INV-12')).toEqual([{ text: 'INV-1', different: true }])
})

test('the next case follows the order of the queue', () => {
  const row = (id: number, date: string) => ({ id, date, type: '', status: 'open', amount_cents: 1 })
  const queue = [row(9, '2026-09-01'), row(3, '2026-09-02'), row(7, '2026-09-02')]
  expect(nextCase(queue, { id: 5, date: '2026-09-02' })?.id).toBe(7)
  expect(nextCase(queue, { id: 8, date: '2026-09-03' })?.id).toBe(9) // back to the start
  expect(nextCase([], { id: 1, date: '2026-09-01' })).toBeUndefined()
})
