import type { CaseSummary } from './api.ts'

/** The next case in the queue, or the first one when this was the last. */
export function nextCase(queue: CaseSummary[], current: { id: number; date: string }) {
  const later = queue.find(
    (item) => item.date > current.date || (item.date === current.date && item.id > current.id),
  )
  return later ?? queue[0]
}
