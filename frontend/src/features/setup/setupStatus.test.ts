import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  fetchSetupStatus,
  formatBytes,
  formatTimeLeft,
  percentDone,
  retryText,
  type SetupStatus,
} from './setupStatus'

const DOWNLOADING: SetupStatus = {
  state: 'downloading',
  done_bytes: 31 * 1024 ** 2,
  total_bytes: 2.2 * 1024 ** 3,
  seconds_left: 780,
  item: 'the chat model',
  attempt: 1,
  attempts: 5,
  trouble: null,
  message: null,
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('the setup page', () => {
  it('shows sizes as the launcher writes them', () => {
    expect(formatBytes(0)).toBe('0 KB')
    expect(formatBytes(31 * 1024 ** 2)).toBe('31 MB')
    expect(formatBytes(2.2 * 1024 ** 3)).toBe('2.2 GB')
  })

  it('rounds the time left to what a student can read', () => {
    expect(formatTimeLeft(null)).toBe('Working out the time left…')
    expect(formatTimeLeft(40)).toBe('Less than a minute left')
    expect(formatTimeLeft(70)).toBe('About 1 minute left')
    expect(formatTimeLeft(780)).toBe('About 13 minutes left')
    expect(formatTimeLeft(3600)).toBe('About 1 hour left')
    expect(formatTimeLeft(5 * 3600 + 600)).toBe('About 5 hours 10 min left')
  })

  it('counts whole percents, and is full once the tutor starts', () => {
    expect(percentDone(DOWNLOADING)).toBe(1)
    expect(percentDone({ ...DOWNLOADING, total_bytes: 0 })).toBe(0)
    expect(percentDone({ ...DOWNLOADING, state: 'starting' })).toBe(100)
  })

  it('says why it is trying again', () => {
    expect(retryText('network')).toBe('Connection dropped. Trying again…')
    expect(retryText('busy')).toBe('The server is busy. Trying again…')
  })

  it('reads the launcher status, and nothing from tutor-api', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(DOWNLOADING), { status: 200 })))
    await expect(fetchSetupStatus()).resolves.toEqual(DOWNLOADING)

    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })))
    await expect(fetchSetupStatus()).resolves.toBeNull()
  })
})
