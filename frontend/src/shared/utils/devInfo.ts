// What the developer panel shows: the network as the browser reports it, and the models the
// backend says it runs. Development builds only (DevInfo).

import type { SystemInfo } from '../../api/types'

export type DevInfoRow = {
  label: string
  value: string
  // Why it is missing, when it is.
  note?: string
  tone?: 'ok' | 'off'
}

export type DevInfoSection = {
  title: string
  rows: DevInfoRow[]
}

// Without system info, the models section says whether the backend is still being asked or did
// not answer.
export function devInfoSections(
  info: SystemInfo | null,
  online: boolean,
  failure?: string,
): DevInfoSection[] {
  const network: DevInfoSection = {
    title: 'Network',
    rows: [{ label: 'Internet', value: online ? 'Online' : 'Offline', tone: online ? 'ok' : 'off' }],
  }
  const title = 'Models, in the backend'
  if (!info) {
    const status: DevInfoRow = failure
      ? { label: 'Backend', value: 'Not reachable', note: failure, tone: 'off' }
      : { label: 'Backend', value: 'Asking…' }
    return [network, { title, rows: [status] }]
  }
  const model = (label: string, id: string | null | undefined): DevInfoRow =>
    id ? { label, value: id } : { label, value: 'Not running', tone: 'off' }
  return [
    network,
    {
      title,
      rows: [
        model('Speech to text', info.models.stt),
        model('Text to speech', info.models.tts_voice),
        model('Chat model', info.models.llm),
        model('Embeddings', info.models.embedder),
      ],
    },
  ]
}
