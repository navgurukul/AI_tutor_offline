import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { Problem, SupportCard as Card } from '../../../api/types';
import PracticeCard from '../../practice/PracticeCard';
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
      onExplainSimpler={() => undefined}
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
  it('shows Make It Simpler on an ordinary answer but not under or as a support card', () => {
    const text = 'Photosynthesis makes food from light.';
    expect(render({ id: 'a', role: 'tutor', text, at: 1 })).toContain('Make It Simpler');
    expect(render({ id: 'a', role: 'tutor', text, supportCardAfter: CARD, at: 1 })).not.toContain(
      'Make It Simpler',
    );
    expect(
      render({ id: 'a', role: 'tutor', text: CARD.spoken, supportCard: CARD, at: 1 }),
    ).not.toContain('Make It Simpler');
  });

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

  it('never shows a Your turn card, or its question, under a support card (#58)', () => {
    const html = renderToStaticMarkup(
      <MessageList
        messages={[
          QUESTION,
          {
            id: 'a',
            turnId: 't1',
            role: 'tutor',
            text: "I'm really sorry you feel this way.\n\nPractice question: What is inertia?",
            supportCardAfter: CARD,
            at: 1,
          },
        ]}
        thinking={null}
        error={null}
        speakingId={null}
        spokenWord={-1}
        renderPractice={(_message, question) => <div data-testid="your-turn">{question}</div>}
      />,
    );

    expect(html).toContain('>14416<');
    expect(html).toContain('sorry');
    expect(html).not.toContain('your-turn');
    expect(html).not.toContain('What is inertia?');
  });

  it('shows a Your turn card under an ordinary answer', () => {
    const html = renderToStaticMarkup(
      <MessageList
        messages={[
          QUESTION,
          { id: 'a', turnId: 't1', role: 'tutor', text: 'Inertia resists change.\n\nPractice question: What is inertia?', at: 1 },
        ]}
        thinking={null}
        error={null}
        speakingId={null}
        spokenWord={-1}
        renderPractice={(_message, question) => <div data-testid="your-turn">{question}</div>}
      />,
    );

    expect(html).toContain('data-testid="your-turn"');
    expect(html).toContain('What is inertia?');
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
  it('says an answer is not from the textbook, in place of the book line', () => {
    const html = render({
      id: 'a',
      role: 'tutor',
      text: 'Inertia resists change.',
      notFromBooks: true,
      model: 'openai_compat:deepseek-flash',
      at: 1,
    });

    expect(html).toContain('Not from your textbook. Check it with your book or teacher.');
    expect(html.indexOf('AnsweredBy')).toBeGreaterThan(html.indexOf('NotFromBooks'));
    expect(html).not.toContain('SourceLine');
  });

  it('never says it beside a book line', () => {
    const html = render({
      id: 'a',
      role: 'tutor',
      text: 'Inertia resists change.',
      source: { label: 'NCERT · Class 9 Science · Ch 9 · p. 116', detail: 'Science, Chapter 9 · p. 116' },
      notFromBooks: true,
      at: 1,
    });

    expect(html).toContain('SourceLine');
    expect(html).not.toContain('Not from your textbook');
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
    let captured: unknown;
    const html = renderToStaticMarkup(
      <MessageList
        messages={[
          { id: 'q1', role: 'student', text: 'What is combustion?', at: 1 },
          { id: 'a1', turnId: 't1', role: 'tutor', text: 'Burning.\n\nPractice question: Needs oxygen?', practiceAttempt: { attemptId: 'att-1', selfCheck: null }, at: 2 },
          { id: 'q2', role: 'student', text: 'Fast reaction?', at: 3 },
          { id: 'a2', turnId: 't2', role: 'tutor', text: 'Fast reactions happen quickly.', at: 4 },
          { id: 'q3', role: 'student', text: 'My answer: yes', practiceTurnId: 't1', at: 5 },
          { id: 'a3', turnId: 't3', role: 'tutor', text: 'Yes, oxygen supports combustion.', practiceTurnId: 't1', at: 6 },
        ]}
        thinking={null} error={null} speakingId={null} spokenWord={-1}
        renderPractice={(m, q, isActive, exp) => {
          if (m.turnId === 't1') captured = { q, isActive, exp };
          return <div>{q} | {exp?.text}</div>;
        }}
      />,
    );
    expect(html).not.toContain('My answer: yes');
    expect(captured).toMatchObject({ q: 'Needs oxygen?', isActive: false, exp: { reply: 'yes', text: 'Yes, oxygen supports combustion.', streaming: false, attemptId: 'att-1', selfCheck: null } });
    expect(html.indexOf('Yes, oxygen supports combustion.')).toBeLessThan(html.indexOf('Fast reaction?'));
  });

  it('says in the Your turn card that its explanation is not from the textbook', () => {
    const html = renderToStaticMarkup(
      <MessageList
        messages={[
          { id: 'q1', role: 'student', text: 'What is inertia?', at: 1 },
          { id: 'a1', turnId: 't1', role: 'tutor', text: 'It resists.\n\nPractice question: At rest?', at: 2 },
          { id: 'q2', role: 'student', text: 'My answer: yes', practiceTurnId: 't1', at: 3 },
          { id: 'a2', turnId: 't2', role: 'tutor', text: 'It stays at rest.', practiceTurnId: 't1', notFromBooks: true, at: 4 },
        ]}
        thinking={null} error={null} speakingId={null} spokenWord={-1}
        renderPractice={(_m, question, isActiveTurn, explanation) => (
          <PracticeCard
            question={question}
            explanation={explanation}
            isActiveTurn={isActiveTurn}
            onAnswer={async () => ({ right: false, answer: null, attempt_id: null })}
            onExplain={() => undefined}
            onSelfCheck={() => undefined}
            onHint={async () => ({ hint: null, source: null })}
          />
        )}
      />,
    );

    expect(html).toContain('Not from your textbook. Check it with your book or teacher.');
  });

  it('renders saved self-check result without Writing status when reloaded with no linked explanation (#95)', () => {
    const html = renderToStaticMarkup(
      <MessageList
        messages={[
          { id: 'q1', role: 'student', text: 'What is combustion?', at: 1 },
          {
            id: 'a1',
            turnId: 't1',
            role: 'tutor',
            text: 'Burning.\n\nPractice question: Needs oxygen?',
            practiceAttempt: { attemptId: 'att-1', reply: 'yes', selfCheck: 'got_it' },
            at: 2,
          },
          { id: 'q2', role: 'student', text: 'My answer: yes', practiceTurnId: 't1', at: 3 },
        ]}
        thinking={null}
        error={null}
        speakingId={null}
        spokenWord={-1}
        busy={false}
        renderPractice={(_m, question, isActiveTurn, explanation) => (
          <PracticeCard
            question={question}
            explanation={explanation}
            isActiveTurn={isActiveTurn}
            onAnswer={async () => ({ right: false, answer: null, attempt_id: null })}
            onExplain={() => undefined}
            onSelfCheck={() => undefined}
            onHint={async () => ({ hint: null, source: null })}
          />
        )}
      />,
    );

    expect(html).toContain('Great work! It is saved in My practice.');
    expect(html).not.toContain('Writing the right answer here...');
  });
});
