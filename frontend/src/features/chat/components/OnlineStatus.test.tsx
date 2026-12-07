import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import OnlineStatus from './OnlineStatus';

const none = () => undefined;

describe('OnlineStatus', () => {
  it('is a switch, on and green, while DeepSeek answers', () => {
    const html = renderToStaticMarkup(
      <OnlineStatus state={{ switchable: true, enabled: true, online: true }} onToggle={none} />,
    );
    expect(html).toContain('role="switch"');
    expect(html).toContain('aria-checked="true"');
    expect(html).toContain('>Online<');
    expect(html).toContain('online');
  });

  it('says Reconnecting, not Offline, while switched on but DeepSeek cannot be reached', () => {
    const html = renderToStaticMarkup(
      <OnlineStatus state={{ switchable: true, enabled: true, online: false }} onToggle={none} />,
    );
    expect(html).toContain('aria-checked="true"');
    expect(html).toContain('>Reconnecting<');
    expect(html).not.toContain('>Offline<');
    expect(html).toContain('No internet');
    expect(html).not.toContain('>Online<');
  });

  it('is off and grey while switched off', () => {
    const html = renderToStaticMarkup(
      <OnlineStatus state={{ switchable: true, enabled: false, online: false }} onToggle={none} />,
    );
    expect(html).toContain('aria-checked="false"');
    expect(html).toContain('>Offline<');
  });

  it('is a plain Offline label, not a switch, when there is no online model', () => {
    const html = renderToStaticMarkup(
      <OnlineStatus state={{ switchable: false, enabled: false, online: false }} onToggle={none} />,
    );
    expect(html).not.toContain('role="switch"');
    expect(html).toContain('Offline');
  });

  it('shows Online without a switch for a standalone online model', () => {
    const html = renderToStaticMarkup(
      <OnlineStatus state={{ switchable: false, enabled: false, online: true }} onToggle={none} />,
    );
    expect(html).not.toContain('role="switch"');
    expect(html).toContain('Online');
  });

  it('shows nothing before the first check', () => {
    expect(renderToStaticMarkup(<OnlineStatus state={null} onToggle={none} />)).toBe('');
  });
});
