import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { Problem, SupportCard as Card } from '../../../api/types';
import type { ChatMessage } from '../chatTypes';
import { MessageList } from './MessageList';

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

const messages: ChatMessage[] = [
  { id: 'question-1', role: 'student', text: 'Explain Newton’s first law.', at: 1 },
];

const responseError: Problem = {
  type: 'urn:ai-tutor:error:unreachable',
  title: "Can't reach the tutor",
  status: 0,
  code: 'UNREACHABLE',
  detail: "The tutor isn't responding.",
};

function renderMessageList(error: Problem | null, speechNotice: string | null): string {
  return renderToStaticMarkup(
    <MessageList
      messages={messages}
      thinking={null}
      error={error}
      speechNotice={speechNotice}
      speakingId={null}
      spokenWord={-1}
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

  it('renders textbook source and Answered by side-by-side inside metaRow', () => {
    const html = render({
      id: 'a',
      role: 'tutor',
      text: 'Inertia resists change.',
      source: {
        label: 'NCERT · Class 9 Science · Ch 9 · p. 116',
        detail: 'Science, Chapter 9 · p. 116',
      },
      model: 'openai_compat:deepseek-chat',
      at: 1,
    });

    const metaStart = html.indexOf('metaRow');
    expect(metaStart).toBeGreaterThan(-1);
    expect(html).toContain('NCERT · Class 9 Science · Ch 9 · p. 116');
    expect(html).toContain('Answered by DeepSeek');
    expect(html).toContain('metaDivider');
    expect(html.indexOf('SourceLine')).toBeGreaterThan(metaStart);
    expect(html.indexOf('AnsweredBy')).toBeGreaterThan(html.indexOf('SourceLine'));
  });
});

describe('MessageList status notices', () => {
  it('renders TTS failure feedback as a warning status, not an error alert', () => {
    const html = renderMessageList(null, 'The written answer is unchanged. Try Hear Again to replay it.');

    expect(html).toContain('role="status"');
    expect(html).not.toContain('role="alert"');
    expect(html).toContain('The written answer is unchanged. Try Hear Again to replay it.');
  });

  it('keeps tutor/API failures as errors alongside separate speech feedback', () => {
    const html = renderMessageList(responseError, 'Speech could not be completed.');

    expect(html).toContain('role="alert"');
    expect(html).toContain("The tutor isn&#x27;t responding.");
    expect(html).toContain('role="status"');
    expect(html).toContain('Speech could not be completed.');
  });

  it('filters practice_answer bubbles from the bottom timeline and passes explanation to matching PracticeCard', () => {
    let capturedForTurn1: unknown;
    const html = renderToStaticMarkup(
      <MessageList
        messages={[
          { id: 'q1', role: 'student', text: 'What is combustion?', at: 1 },
          {
            id: 'a1',
            turnId: 't1',
            role: 'tutor',
            text: 'Combustion is burning.\n\nPractice question: Does combustion need oxygen?',
            practiceAttempt: { attemptId: 'att-1', selfCheck: null },
            at: 2,
          },
          { id: 'q2', role: 'student', text: 'What is a fast reaction?', at: 3 },
          {
            id: 'a2',
            turnId: 't2',
            role: 'tutor',
            text: 'Fast reactions happen quickly.',
            at: 4,
          },
          { id: 'q3', role: 'student', text: 'My answer: yes', practiceTurnId: 't1', at: 5 },
          {
            id: 'a3',
            turnId: 't3',
            role: 'tutor',
            text: 'Yes, oxygen is required for combustion.',
            practiceTurnId: 't1',
            at: 6,
          },
        ]}
        thinking={null}
        error={null}
        speakingId={null}
        spokenWord={-1}
        renderPractice={(message, question, isActiveTurn, explanation) => {
          if (message.turnId === 't1') capturedForTurn1 = { question, isActiveTurn, explanation };
          return (
            <div data-card={message.turnId}>
              {question} | {explanation?.reply} | {explanation?.text}
            </div>
          );
        }}
      />,
    );

    expect(html).not.toContain('My answer: yes');
    expect(capturedForTurn1).toEqual({
      question: 'Does combustion need oxygen?',
      isActiveTurn: false,
      explanation: {
        reply: 'yes',
        text: 'Yes, oxygen is required for combustion.',
        source: undefined,
        model: undefined,
        streaming: false,
        speaking: false,
        spokenWord: undefined,
        attemptId: 'att-1',
        selfCheck: null,
      },
    });
    // The explanation appears inside Turn 1's card before Turn 2, not at the bottom of the chat.
    expect(html.indexOf('Yes, oxygen is required for combustion.')).toBeLessThan(
      html.indexOf('What is a fast reaction?'),
    );
  });
});
