import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { APP_ICON, APP_NAME, APP_TITLE } from './config'

const frontend = resolve(__dirname, '../../..')
const indexHtml = readFileSync(resolve(frontend, 'index.html'), 'utf-8')
const publicFile = (href: string) => resolve(frontend, 'public', href.replace(/^\//, ''))

describe('app identity', () => {
  it('names the app MITRA, with the full title for the tab and window', () => {
    expect(APP_NAME).toBe('MITRA')
    expect(APP_TITLE).toBe('MITRA: My Interactive Tutor, Runs Anywhere')
  })

  it('gives the browser tab the full title', () => {
    expect(indexHtml).toContain(`<title>${APP_TITLE}</title>`)
  })

  it('uses the 16 px drawing for the tab icon, with bigger pngs for the window', () => {
    const icons = [...indexHtml.matchAll(/<link rel="icon"[^>]*href="([^"]+)"/g)].map((m) => m[1] ?? '')
    expect(icons[0]).toBe('/icons/mitra-16.svg')
    expect(icons).toEqual(expect.arrayContaining(['/icons/mitra-32.png', '/icons/mitra-256.png']))
    for (const href of [...icons, APP_ICON]) expect(existsSync(publicFile(href))).toBe(true)
  })
})
