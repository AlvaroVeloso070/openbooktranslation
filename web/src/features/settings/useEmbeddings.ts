/**
 * The embedding providers as the Quality panel uses them (E17, ADR 0017): what this machine has
 * (`GET /api/embeddings`), and downloading a model with progress, either an in-process model
 * (`/api/embeddings/models/download`) or an Ollama one (the Ollama download routes of E15).
 *
 * Downloads run in the server: when the panel opens while an in-process download runs, it attaches
 * to it. One download at a time.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { PULL_EVENTS_URL, setupApi, type PullFinishedEvent, type PullProgressEvent } from '@/features/engineSetup/setupApi'
import { getT } from '@/i18n'
import { call, client, type CallOptions } from '@/lib/api/client'
import type { components } from '@/lib/api/schema'
import { followTask } from '@/lib/taskStream'

export type EmbeddingsStatus = components['schemas']['EmbeddingsOut']
export type EmbeddingModel = components['schemas']['EmbeddingModelOut']
export type Provider = 'none' | 'ollama' | 'onnx' | 'fake'
type Via = 'onnx' | 'ollama'

export const EMBEDDING_EVENTS_URL = '/api/embeddings/models/download/events'

export const embeddingsApi = {
  status: (o?: CallOptions) => call(() => client.GET('/api/embeddings'), o),
  download: (name: string, o?: CallOptions) => call(() => client.POST('/api/embeddings/models/download', { body: { name } }), o),
  latest: (o?: CallOptions) => call(() => client.GET('/api/embeddings/models/download'), o),
  cancel: (o?: CallOptions) => call(() => client.DELETE('/api/embeddings/models/download'), o),
}

export type DownloadPhase = 'idle' | 'starting' | 'running' | 'cancelling' | PullFinishedEvent['status']

export interface Download {
  phase: DownloadPhase
  via: Via | null
  name: string | null
  progress: PullProgressEvent | null
  message: string | null
}

const IDLE: Download = { phase: 'idle', via: null, name: null, progress: null, message: null }
const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error))

/** Whether Ollama has `name` (`bge-m3` matches `bge-m3:latest`). */
export function ollamaHas(models: readonly string[] | null | undefined, name: string): boolean {
  return !!models?.some((m) => m === name || (!name.includes(':') && m === `${name}:latest`))
}

/** The `pipeline_defaults` keys the meaning checks set (for "Use the approach's values"). */
export const EMBEDDING_PATHS = ['embeddings', 'stages.translate.context.similar_blocks', 'stages.analyze.sampling']

interface View {
  status: EmbeddingsStatus | null
  error: string | null
}

export function useEmbeddings() {
  const [view, setView] = useState<View>({ status: null, error: null })
  const [download, setDownload] = useState<Download>(IDLE)
  const stopStream = useRef<(() => void) | null>(null)
  const live = useRef(true)
  const patch = useCallback((value: Partial<Download>) => {
    if (live.current) setDownload((d) => ({ ...d, ...value }))
  }, [])
  const show = useCallback((value: View) => {
    if (live.current) setView(value)
  }, [])

  const load = useCallback(async () => {
    try {
      show({ status: await embeddingsApi.status({ toast: false }), error: null })
    } catch (e) {
      show({ status: null, error: messageOf(e) })
    }
  }, [show])

  const follow = useCallback(
    (via: Via) => {
      stopStream.current?.()
      stopStream.current = followTask<PullProgressEvent, PullFinishedEvent>(via === 'onnx' ? EMBEDDING_EVENTS_URL : PULL_EVENTS_URL, {
        types: ['progress'],
        onEvent: (event) => patch({ progress: event }),
        onFinished: (event) => {
          stopStream.current = null
          patch({ phase: event.status, message: event.message })
          if (event.status === 'succeeded') void load()
        },
        onLost: () => {
          stopStream.current = null
          patch({ phase: 'failed', message: getT().settings.quality.embeddings.lost })
        },
      })
    },
    [load, patch],
  )

  useEffect(() => {
    live.current = true
    void load()
    embeddingsApi.latest({ toast: false }).then(
      (latest) => {
        if (latest.status !== 'running' || !live.current) return
        patch({ phase: 'running', via: 'onnx', name: latest.name, progress: null })
        follow('onnx')
      },
      () => {}, // 404: no download in this server run
    )
    return () => {
      live.current = false
      stopStream.current?.()
      stopStream.current = null
    }
  }, [load, follow, patch])

  const start = async (via: Via, name: string) => {
    patch({ phase: 'starting', via, name, progress: null, message: null })
    try {
      if (via === 'onnx') await embeddingsApi.download(name, { toast: false })
      else await setupApi.pullModel(name, { toast: false })
      patch({ phase: 'running' })
      follow(via)
    } catch (e) {
      patch({ phase: 'failed', message: messageOf(e) })
    }
  }

  const cancel = async () => {
    const via = download.via
    patch({ phase: 'cancelling' })
    try {
      if (via === 'ollama') await setupApi.cancelPull({ toast: false })
      else await embeddingsApi.cancel({ toast: false })
      // The stream's `finished` (cancelled) says when it stopped.
    } catch {
      patch({ phase: 'running' })
    }
  }

  return { status: view.status, error: view.error, download, load, start, cancel }
}
