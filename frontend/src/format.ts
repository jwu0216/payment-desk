// Small functions that turn stored values into something easy to read.

const dollars = new Intl.NumberFormat('en-CA', { style: 'currency', currency: 'CAD' })

/** 123450 -> "$1,234.50". The API always sends whole cents. */
export function money(cents: number): string {
  return dollars.format(cents / 100)
}

/** Whole days from one date to another: ("2026-09-01", "2026-09-04") -> 3 */
export function daysBetween(from: string, to: string): number {
  return Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000)
}

export const CASE_TYPES: Record<string, string> = {
  recorded_twice: 'Recorded twice',
  used_before: 'Reference used before',
  split_payment: 'Split payment',
  bank_fee: 'Bank fee',
  late_arrival: 'Late arrival',
  combined_payment: 'Combined payment',
  reference_typo: 'Reference typo',
  reference_style: 'Reference written differently',
  money_returned: 'Money returned',
  spot_check: 'Spot check',
  unmatched_payment: 'Payment without a match',
  unmatched_bank_line: 'Bank line without a match',
}

export function caseType(type: string): string {
  return CASE_TYPES[type] ?? type
}

export type Piece = { text: string; different: boolean }

/** Split text into pieces, marking the characters that differ from `other`. */
export function markDifferences(text: string, other: string): Piece[] {
  if (text.length !== other.length) return [{ text, different: true }]
  const pieces: Piece[] = []
  for (let i = 0; i < text.length; i++) {
    const different = text[i] !== other[i]
    const last = pieces.at(-1)
    if (last && last.different === different) last.text += text[i]
    else pieces.push({ text: text[i], different })
  }
  return pieces
}
