import { createContext } from 'react'
import type { Settings } from './api.ts'

export const NORMAL: Settings = { demo: false, reviewer: null, notes: {} }

/** Lets any page know whether this is the demo. */
export const SettingsContext = createContext(NORMAL)
