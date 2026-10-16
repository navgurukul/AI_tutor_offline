import { describe, expect, it } from 'vitest'

import type { SystemInfo } from '../../api/types'
import { devInfoSections } from './devInfo'

const info: SystemInfo = {
  app_version: '0.1.0+7ce8bd7',
  api_version: 'v1',
  packaged: false,
  models: { llm: 'ollama:qwen3.5:2b-q4_K_M', stt: 'canary-180m-flash-int8', tts_voice: 'en_IN-indian_accent_60' },
}

describe('devInfoSections', () => {
  it('shows the network, and every model the backend runs or that it is not running', () => {
    expect(devInfoSections(info, true)).toEqual([
      { title: 'Network', rows: [{ label: 'Internet', value: 'Online', tone: 'ok' }] },
      {
        title: 'Models, in the backend',
        rows: [
          { label: 'Speech to text', value: 'canary-180m-flash-int8' },
          { label: 'Text to speech', value: 'en_IN-indian_accent_60' },
          { label: 'Chat model', value: 'ollama:qwen3.5:2b-q4_K_M' },
          { label: 'Embeddings', value: 'Not running', tone: 'off' },
        ],
      },
    ])
  })

  it('says when the browser is offline', () => {
    expect(devInfoSections(info, false)[0]?.rows).toEqual([{ label: 'Internet', value: 'Offline', tone: 'off' }])
  })

  it('says whether the backend is still being asked or did not answer', () => {
    expect(devInfoSections(null, true)[1]?.rows).toEqual([{ label: 'Backend', value: 'Asking…' }])
    expect(devInfoSections(null, true, 'Failed to fetch')[1]?.rows).toEqual([
      { label: 'Backend', value: 'Not reachable', note: 'Failed to fetch', tone: 'off' },
    ])
  })
})
