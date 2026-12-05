/** The local server's health (`GET /api/health`): version and engine override, for About and the sidebar. */
import { create } from 'zustand'
import { api } from '@/lib/api/client'
import type { HealthOut } from '@/lib/api/types'

interface ServerState {
  health: HealthOut | null
  /** The last check failed: the server is not reachable. */
  offline: boolean
  load: () => Promise<void>
}

export const useServer = create<ServerState>()((set) => ({
  health: null,
  offline: false,
  load: async () => {
    try {
      set({ health: await api.health({ toast: false }), offline: false })
    } catch {
      set({ offline: true })
    }
  },
}))
