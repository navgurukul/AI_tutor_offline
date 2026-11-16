import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import OnlineStatus from './OnlineStatus';

describe('OnlineStatus', () => {
  it('shows Online with the green dot when answers come from DeepSeek', () => {
    const html = renderToStaticMarkup(<OnlineStatus online={true} />);
    expect(html).toContain('Online');
    expect(html).toContain('online');
    expect(html).toContain('answers come from DeepSeek');
  });

  it('shows Offline when answers come from the laptop', () => {
    const html = renderToStaticMarkup(<OnlineStatus online={false} />);
    expect(html).toContain('Offline');
    expect(html).toContain('answers come from this laptop');
  });

  it('shows nothing before the first check', () => {
    expect(renderToStaticMarkup(<OnlineStatus online={null} />)).toBe('');
  });
});
