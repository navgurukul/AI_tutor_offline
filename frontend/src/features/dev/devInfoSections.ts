// What the developer panel shows: the network as the browser reports it, which engine took the
// last dictation and whether Chrome's language pack is ready, and the models the backend says it
// runs. Development builds only (DevInfo).

import type { SystemInfo } from '../../api/types'
import type { EngineUse } from '../voice/lastEngine'
import {
  HINDI_ON_DEVICE_LANG,
  ON_DEVICE_LANG,
  type OnDeviceStatus,
  type SpeechEngine,
} from '../voice/onDeviceSpeech'

export type DevInfoRow = {
  label: string
  value: string
  // Why it is missing, when it is, or why that engine took the dictation.
  note?: string
  tone?: 'ok' | 'off'
}

export type DevInfoSection = {
  title: string
  rows: DevInfoRow[]
}

// Web Speech first; the backend's recognizer (Canary in the development profile) otherwise.
export type DictationState = {
  last: EngineUse | null
  // Null while it is being checked.
  pack: OnDeviceStatus | null
  // The Hindi pack, which only a student who chooses Hindi installs.
  hindiPack?: OnDeviceStatus | null
  // The failure that sent the rest of this page's dictations to the backend.
  disabledBy: string | null
}

const ENGINES: Record<SpeechEngine, string> = {
  webspeech: 'Web Speech (Chrome, on device)',
  sherpa: 'Backend',
}

const PACK: Record<OnDeviceStatus, string> = {
  available: 'Installed',
  downloadable: 'Not installed',
  downloading: 'Downloading',
  unavailable: 'Unavailable',
  unsupported: 'Not in this browser',
}

// Without system info, the models section says whether the backend is still being asked or did
// not answer.
export function devInfoSections(
  info: SystemInfo | null,
  online: boolean,
  failure?: string,
  dictation?: DictationState,
): DevInfoSection[] {
  const network: DevInfoSection = {
    title: 'Network',
    rows: [{ label: 'Internet', value: online ? 'Online' : 'Offline', tone: online ? 'ok' : 'off' }],
  }
  const sections = dictation ? [network, dictationSection(dictation)] : [network]
  const title = 'Models, in the backend'
  if (!info) {
    const status: DevInfoRow = failure
      ? { label: 'Backend', value: 'Not reachable', note: failure, tone: 'off' }
      : { label: 'Backend', value: 'Asking…' }
    return [...sections, { title, rows: [status] }]
  }
  const model = (label: string, id: string | null | undefined): DevInfoRow =>
    id ? { label, value: id } : { label, value: 'Not running', tone: 'off' }
  return [
    ...sections,
    {
      title,
      rows: [
        model('Speech to text (English)', info.models.stt),
        model('Speech to text (Hindi)', info.models.stt_hindi),
        model('Text to speech', info.models.tts_voice),
        model('Chat model', info.models.llm),
        model('Embeddings', info.models.embedder),
        model('Hindi translation', info.models.translator),
      ],
    },
  ]
}

function dictationSection({ last, pack, hindiPack, disabledBy }: DictationState): DevInfoSection {
  const lastRow: DevInfoRow = last
    ? {
        label: 'Last dictation',
        value: last.model ? `${ENGINES[last.engine]} · ${last.model}` : ENGINES[last.engine],
        note: last.reason,
      }
    : { label: 'Last dictation', value: 'None yet' }
  const packRow: DevInfoRow = {
    label: 'Chrome pack',
    value: `${ON_DEVICE_LANG} · ${pack ? PACK[pack] : 'Checking…'}`,
  }
  if (disabledBy) {
    packRow.note = `Web Speech is off for this page (${disabledBy})`
    packRow.tone = 'off'
  } else if (pack === 'available') {
    packRow.tone = 'ok'
  } else if (pack === 'unavailable' || pack === 'unsupported') {
    packRow.tone = 'off'
  }
  const hindiRow: DevInfoRow = {
    label: 'Chrome Hindi pack',
    value: `${HINDI_ON_DEVICE_LANG} · ${hindiPack ? PACK[hindiPack] : 'Checking…'}`,
  }
  if (hindiPack === 'available') hindiRow.tone = 'ok'
  return { title: 'Dictation', rows: [lastRow, packRow, hindiRow] }
}
