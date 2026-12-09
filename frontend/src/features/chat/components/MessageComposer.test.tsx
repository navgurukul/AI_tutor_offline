import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { MessageComposer } from './MessageComposer';

const none = () => undefined;

describe('MessageComposer dock', () => {
  it('says Tap to speak in a chat', () => {
    const html = renderToStaticMarkup(<MessageComposer onSend={none} />);
    expect(html).toContain('Tap to speak');
    expect(html).not.toContain('Ask something new');
  });

  it('is for a new question while a Your turn card waits for an answer', () => {
    const html = renderToStaticMarkup(<MessageComposer onSend={none} quiet />);
    expect(html).toContain('Ask something new');
    expect(html).not.toContain('Tap to speak');
    expect(html).toContain('quiet');
  });
});
