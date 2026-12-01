import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { SupportCard as Card } from '../../../api/types';
import type { ChatMessage } from '../chatTypes';
import MessageList from './MessageList';

const CARD: Card = {
  language: 'en',
  title: "You don't have to face this alone",
  message: 'Please talk to someone who can help. These calls are free.',
  helplines: [{ name: 'Tele-MANAS', number: '14416', what: 'Talk to a counsellor' }],
  trusted_adult: 'You can also talk to a parent, a teacher or another adult you trust.',
  spoken: 'Tele-MANAS: one four four one six.',
};

const QUESTION: ChatMessage = { id: 'q', role: 'student', text: 'everything feels pointless', at: 0 };

function render(answer: ChatMessage): string {
  return renderToStaticMarkup(
    <MessageList
      messages={[QUESTION, answer]}
      thinking={null}
      error={null}
      speakingId={null}
      spokenWord={-1}
      onSpeak={() => undefined}
    />,
  );
}

describe('MessageList support card', () => {
  it('shows the card above the reply when the model sensed distress', () => {
    const html = render({
      id: 'a',
      role: 'tutor',
      text: "I'm really sorry you feel this way. Please talk to an adult you trust.",
      supportCardAfter: CARD,
      at: 1,
    });

    expect(html).toContain('sorry');
    expect(html).toContain('>14416<');
    // First, where it is seen: under a reply it came after (demo of 1 Dec 2026).
    expect(html.indexOf('>14416<')).toBeLessThan(html.indexOf('sorry'));
    expect(html).toContain('Read the numbers again');
  });

  it('shows the card alone, in place of the answer, when the crisis list matched', () => {
    const html = render({ id: 'a', role: 'tutor', text: CARD.spoken, supportCard: CARD, at: 1 });

    expect(html).toContain('>14416<');
    expect(html).not.toContain('one four four one six'); // the voice's script is not shown
  });

  it('shows an ordinary answer with no card', () => {
    const html = render({ id: 'a', role: 'tutor', text: 'Inertia resists change.', at: 1 });

    expect(html).toContain('Inertia');
    expect(html).not.toContain('14416');
  });
});
