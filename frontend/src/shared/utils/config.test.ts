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

  it('links a manifest that lets Chrome install MITRA with its own name and icons', () => {
    const href = /<link rel="manifest" href="([^"]+)"/.exec(indexHtml)?.[1] ?? ''
    expect(href).toBe('/manifest.webmanifest')
    const manifest = JSON.parse(readFileSync(publicFile(href), 'utf-8')) as {
      name: string
      short_name: string
      start_url: string
      display: string
      icons: { src: string; sizes: string; type: string }[]
    }
    expect(manifest.name).toBe(APP_TITLE)
    expect(manifest.short_name).toBe(APP_NAME)
    expect(manifest.start_url).toBe('/')
    expect(manifest.display).toBe('standalone')

    const pngs = manifest.icons.filter((icon) => icon.type === 'image/png')
    expect(pngs.map((icon) => icon.sizes)).toEqual(expect.arrayContaining(['192x192', '512x512']))
    for (const icon of manifest.icons) expect(existsSync(publicFile(icon.src))).toBe(true)
    for (const icon of pngs) {
      // A png's width and height are the big-endian numbers at bytes 16 and 20.
      const png = readFileSync(publicFile(icon.src))
      expect(`${png.readUInt32BE(16)}x${png.readUInt32BE(20)}`).toBe(icon.sizes)
    }
  })
})
