import { expect, test } from 'vitest'
import { daysBetween, markDifferences, money } from './format.ts'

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
