import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { APP_ICON } from '../../shared/utils/config'
import SetupScreen from './SetupScreen'
import type { SetupStatus } from './setupStatus'

const STARTING: SetupStatus = {
  state: 'starting',
  done_bytes: 0,
  total_bytes: 0,
  seconds_left: null,
  item: null,
  attempt: 0,
  attempts: 0,
  trouble: null,
  message: null,
}

describe('SetupScreen', () => {
  it('shows the MITRA icon and name, not the old one', () => {
    const html = renderToStaticMarkup(<SetupScreen status={STARTING} onTryAgain={() => {}} />)
    expect(html).toContain(`src="${APP_ICON}"`)
    expect(html).toContain('Getting MITRA ready')
    expect(html).toContain('Starting MITRA…')
    expect(html).not.toContain('AI Tutor')
  })
})
