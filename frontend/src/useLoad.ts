import { useEffect, useState } from 'react'

type State<T> = { key: string; data?: T; error?: string }

/** Load something when the page opens, and again whenever `key` changes. */
export function useLoad<T>(key: string, load: () => Promise<T>): { data?: T; error?: string } {
  const [state, setState] = useState<State<T>>({ key })

  useEffect(() => {
    // If the reviewer moves on before the answer arrives, ignore the old answer.
    let current = true
    load().then(
      (data) => current && setState({ key, data }),
      (error: Error) => current && setState({ key, error: error.message }),
    )
    return () => {
      current = false
    }
    // `load` is a new function every time the page draws, so only `key` counts.
    // oxlint-disable-next-line react/exhaustive-deps
  }, [key])

  return state.key === key ? state : {}
}
