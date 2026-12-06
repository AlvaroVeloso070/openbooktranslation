/**
 * The state of the three setup tasks (E15) as components use them:
 *
 * - {@link useInstall}: the engine's install plan, then running its recipe after the user
 *   confirmed, with the installer's output from the event stream; a prerequisite (Node.js)
 *   is followed by the plan for the engine itself.
 * - {@link useSignIn}: open the vendor's sign-in in a terminal window, then check the engine's
 *   health every 5 seconds (skipping the server's cache) for up to 10 minutes, until it is ready
 *   or the user cancels. The app never sees what happens in the window.
 * - {@link useStart}: start Ollama when it is installed but not running, then check it every
 *   second (skipping the cache) for up to 30 seconds, until it answers. {@link startOllama} does
 *   the same where no card shows it (the engine select), with toasts.
 * - {@link useModelPull}: the recommended Ollama model and its download, with progress.
 *
 * Installs and downloads run in the server: a component that mounts while one runs (the
 * assistant reopened, a card expanded again) attaches to it. The sign-in wait belongs to the
 * component and stops when it unmounts.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { getT } from '@/i18n'
import { ApiError } from '@/lib/api/client'
import { pollUntil } from '@/lib/poll'
import { followTask } from '@/lib/taskStream'
import { useEngines } from '@/stores/engines'
import {
  installEventsUrl,
  PULL_EVENTS_URL,
  setupApi,
  type Install,
  type InstallFinishedEvent,
  type InstallLineEvent,
  type InstallPlan,
  type InstallStatus,
  type Login,
  type ModelPull,
  type PullFinishedEvent,
  type PullProgressEvent,
  type RecommendedModel,
  type StartAnswer,
} from './setupApi'

/** How often the sign-in wait checks the engine, and for how long. */
export const SIGN_IN_POLL_MS = 5_000
export const SIGN_IN_LIMIT_MS = 10 * 60_000
const OLLAMA = 'ollama'
/** How often the wait after "Start Ollama" checks it, and for how long. */
export const START_POLL_MS = 1_000
export const START_LIMIT_MS = 30_000
/** The installer output kept on screen (the latest lines). */
const MAX_LINES = 500

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error))

// ---------------------------------------------------------------- install

export type InstallPhase = 'idle' | 'starting' | 'running' | 'cancelling' | Exclude<InstallStatus, 'running'>

export interface InstallState {
  plan: InstallPlan | null
  planError: string | null
  phase: InstallPhase
  run: Install | null
  lines: string[]
  /** What the last install or request said (the finished event's message, a 409...). */
  message: string | null
  /** The tool of a prerequisite that was just installed (`node`): the plan now shows the engine's own recipe. */
  prerequisite: string | null
}

const INSTALL_INITIAL: InstallState = { plan: null, planError: null, phase: 'idle', run: null, lines: [], message: null, prerequisite: null }

export function useInstall(engineId: string) {
  const [state, setState] = useState<InstallState>(INSTALL_INITIAL)
  const stopStream = useRef<(() => void) | null>(null)
  const live = useRef(true)
  const patch = useCallback((value: Partial<InstallState> | ((s: InstallState) => Partial<InstallState>)) => {
    if (live.current) setState((s) => ({ ...s, ...(typeof value === 'function' ? value(s) : value) }))
  }, [])

  const loadPlan = useCallback(async () => {
    patch({ planError: null })
    try {
      const plan = await setupApi.installPlan(engineId, { toast: false })
      patch({ plan })
      return plan
    } catch (error) {
      patch({ planError: messageOf(error) })
      return null
    }
  }, [engineId, patch])

  const follow = useCallback(
    (run: Install) => {
      stopStream.current?.()
      stopStream.current = followTask<InstallLineEvent, InstallFinishedEvent>(installEventsUrl(engineId), {
        types: ['line'],
        onEvent: (event) => patch((s) => ({ lines: [...s.lines, event.text].slice(-MAX_LINES) })),
        onFinished: (event) => {
          stopStream.current = null
          if (event.status === 'succeeded' && run.recipe.engine_id !== engineId) {
            // A prerequisite (Node.js): the plan now names the engine's own installer.
            patch({ phase: 'idle', prerequisite: run.recipe.tool, message: null })
            void loadPlan()
            return
          }
          patch({ phase: event.status, message: event.message })
          if (event.status === 'succeeded') void useEngines.getState().check(engineId)
        },
        onLost: () => {
          stopStream.current = null
          patch({ phase: 'failed', message: getT().settings.setup.lostInstaller })
        },
      })
    },
    [engineId, loadPlan, patch],
  )

  useEffect(() => {
    live.current = true
    void loadPlan()
    // Attach to an install that is already running (the assistant or the card was reopened).
    setupApi.latestInstall(engineId, { toast: false }).then(
      (run) => {
        if (run.status !== 'running' || !live.current) return
        patch({ run, phase: 'running', lines: [] })
        follow(run)
      },
      () => {}, // 404: none in this server run
    )
    return () => {
      live.current = false
      stopStream.current?.()
      stopStream.current = null
    }
  }, [engineId, loadPlan, follow, patch])

  const start = async () => {
    const recipe = state.plan?.recipe
    if (!recipe) return
    patch({ phase: 'starting', lines: [], message: null })
    try {
      const run = await setupApi.install(engineId, recipe.id, { toast: false })
      patch({ run, phase: run.status === 'running' ? 'running' : run.status, message: run.message ?? null })
      if (run.status === 'running') follow(run)
      else void useEngines.getState().check(engineId)
    } catch (error) {
      const changed = error instanceof ApiError && error.code === 'plan_changed'
      patch({ phase: 'idle', message: changed ? getT().settings.setup.planChanged : messageOf(error) })
      if (changed) void loadPlan()
    }
  }

  const cancel = async () => {
    patch({ phase: 'cancelling' })
    try {
      await setupApi.cancelInstall(engineId, { toast: false })
      // The stream's `finished` (cancelled) says when it stopped.
    } catch {
      patch((s) => (s.phase === 'cancelling' ? { phase: 'running' } : {}))
    }
  }

  /** Back to the consent step ("Try again"). */
  const reset = () => patch({ phase: 'idle', lines: [], message: null, run: null })

  return { ...state, loadPlan, start, cancel, reset }
}

// ---------------------------------------------------------------- sign in

export type SignInPhase = 'idle' | 'opening' | 'waiting' | 'ready' | 'timed_out'

export function useSignIn(engineId: string) {
  const [phase, setPhase] = useState<SignInPhase>('idle')
  const [login, setLogin] = useState<Login | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const stopPoll = useRef<(() => void) | null>(null)

  const stop = useCallback(() => {
    stopPoll.current?.()
    stopPoll.current = null
  }, [])
  useEffect(() => stop, [stop])

  const isReady = async () => (await useEngines.getState().check(engineId, 0, true))?.status === 'ok'

  const open = async () => {
    stop()
    setPhase('opening')
    setError(null)
    try {
      const answer = await setupApi.login(engineId, { toast: false })
      setLogin(answer)
      setPhase('waiting')
      stopPoll.current = pollUntil(isReady, {
        interval: SIGN_IN_POLL_MS,
        limit: SIGN_IN_LIMIT_MS,
        onDone: () => {
          stopPoll.current = null
          setPhase('ready')
        },
        onTimeout: () => {
          stopPoll.current = null
          setPhase('timed_out')
        },
      })
    } catch (e) {
      setError(messageOf(e))
      setPhase('idle')
    }
  }

  /** "Check again": ask now, besides the polling. */
  const checkNow = async () => {
    setChecking(true)
    const ready = await isReady()
    setChecking(false)
    if (ready) {
      stop()
      setPhase('ready')
    }
    return ready
  }

  const cancel = () => {
    stop()
    setPhase('idle')
  }

  return { phase, login, error, checking, open, checkNow, cancel }
}

// ---------------------------------------------------------------- start Ollama

export type StartPhase = 'idle' | 'starting' | 'waiting' | 'running' | 'not_started' | 'timed_out'

export function useStart(engineId: string) {
  const [phase, setPhase] = useState<StartPhase>('idle')
  const [answer, setAnswer] = useState<StartAnswer | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const stopPoll = useRef<(() => void) | null>(null)

  const stop = useCallback(() => {
    stopPoll.current?.()
    stopPoll.current = null
  }, [])
  useEffect(() => stop, [stop])

  /**
   * Whether it answers now (ready, or running without a model: no longer `can_start`). Said
   * here, as the health that says so already moves the card on and unmounts this flow.
   */
  const answers = async () => {
    const health = await useEngines.getState().check(engineId, 0, true)
    const running = health !== null && !health.can_start
    if (running) toast(getT().settings.setup.ollamaStarted)
    return running
  }

  const start = async () => {
    stop()
    setPhase('starting')
    setError(null)
    try {
      const result = await setupApi.start(engineId, { toast: false })
      setAnswer(result)
      if (!result.started) {
        setPhase('not_started')
        return
      }
      setPhase('waiting')
      stopPoll.current = pollUntil(answers, {
        interval: START_POLL_MS,
        limit: START_LIMIT_MS,
        onDone: () => {
          stopPoll.current = null
          setPhase('running')
        },
        onTimeout: () => {
          stopPoll.current = null
          setPhase('timed_out')
        },
      })
    } catch (e) {
      setError(messageOf(e))
      setPhase('idle')
    }
  }

  /** "Check again" after the wait ran out. */
  const checkNow = async () => {
    setChecking(true)
    const running = await answers()
    setChecking(false)
    if (running) setPhase('running')
  }

  return { phase, answer, error, checking, start, checkNow }
}

/** Whether Ollama answers now (a fresh health check that no longer offers to start it). */
async function ollamaAnswers(): Promise<boolean> {
  const health = await useEngines.getState().check(OLLAMA, 0, true)
  return health !== null && !health.can_start
}

/**
 * Start Ollama from a menu that closes on the click (the engine select): ask the server, wait until
 * Ollama answers (every second, for up to 30 seconds), then fetch its models again. One toast says
 * how it goes; resolves whether Ollama runs.
 */
export async function startOllama(): Promise<boolean> {
  const t = getT().settings.setup
  const id = toast.loading(t.startingOllama)
  try {
    const result = await setupApi.start(OLLAMA, { toast: false })
    if (!result.started) {
      toast.error(result.message, { id, description: result.command || undefined })
      return false
    }
  } catch (e) {
    toast.error(messageOf(e), { id })
    return false
  }
  const running = await new Promise<boolean>((resolve) => {
    pollUntil(ollamaAnswers, { interval: START_POLL_MS, limit: START_LIMIT_MS, onDone: () => resolve(true), onTimeout: () => resolve(false) })
  })
  if (!running) {
    toast.error(t.startTimedOut, { id })
    return false
  }
  await useEngines.getState().loadModels(OLLAMA, true)
  toast.success(t.ollamaStarted, { id, description: getT().translate.select.pickModel })
  return true
}

// ---------------------------------------------------------------- Ollama model download

export type PullPhase = 'idle' | 'starting' | 'running' | 'cancelling' | ModelPull['status']

export interface PullState {
  recommended: RecommendedModel | null
  recommendedError: string | null
  phase: PullPhase
  name: string | null
  progress: PullProgressEvent | null
  message: string | null
}

const PULL_INITIAL: PullState = { recommended: null, recommendedError: null, phase: 'idle', name: null, progress: null, message: null }

export function useModelPull() {
  const [state, setState] = useState<PullState>(PULL_INITIAL)
  const stopStream = useRef<(() => void) | null>(null)
  const live = useRef(true)
  const patch = useCallback((value: Partial<PullState>) => {
    if (live.current) setState((s) => ({ ...s, ...value }))
  }, [])

  const loadRecommended = useCallback(async () => {
    try {
      patch({ recommended: await setupApi.recommendedModel({ toast: false }), recommendedError: null })
    } catch (error) {
      patch({ recommendedError: messageOf(error) })
    }
  }, [patch])

  const follow = useCallback(() => {
    stopStream.current?.()
    stopStream.current = followTask<PullProgressEvent, PullFinishedEvent>(PULL_EVENTS_URL, {
      types: ['progress'],
      onEvent: (event) => patch({ progress: event }),
      onFinished: (event) => {
        stopStream.current = null
        patch({ phase: event.status, message: event.message })
        if (event.status === 'succeeded') {
          void useEngines.getState().check('ollama')
          void useEngines.getState().loadModels('ollama', true)
          void loadRecommended()
        }
      },
      onLost: () => {
        stopStream.current = null
        patch({ phase: 'failed', message: getT().settings.setup.lostDownload })
      },
    })
  }, [loadRecommended, patch])

  useEffect(() => {
    live.current = true
    void loadRecommended()
    setupApi.latestPull({ toast: false }).then(
      (pull) => {
        if (pull.status !== 'running' || !live.current) return
        patch({ phase: 'running', name: pull.name, progress: null })
        follow()
      },
      () => {}, // 404: no download in this server run
    )
    return () => {
      live.current = false
      stopStream.current?.()
      stopStream.current = null
    }
  }, [loadRecommended, follow, patch])

  const start = async (name: string) => {
    patch({ phase: 'starting', name, progress: null, message: null })
    try {
      await setupApi.pullModel(name, { toast: false })
      patch({ phase: 'running' })
      follow()
    } catch (error) {
      patch({ phase: 'failed', message: messageOf(error) })
    }
  }

  const cancel = async () => {
    patch({ phase: 'cancelling' })
    try {
      await setupApi.cancelPull({ toast: false })
    } catch {
      patch({ phase: 'running' })
    }
  }

  const reset = () => patch({ phase: 'idle', progress: null, message: null })

  return { ...state, loadRecommended, start, cancel, reset }
}
