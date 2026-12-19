// @vitest-environment jsdom
import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SupportCard as Card } from '../../../api/types';
import type { ChatMessage } from '../chatTypes';
import MarkdownRenderer from '../../../shared/components/MarkdownRenderer';
import { MessageList } from './MessageList';

// The chat follows the voice down a spoken answer, and only the student's own scrolling stops it.

const FIRST_Q: ChatMessage = { id: 'q1', role: 'student', text: 'What is osmosis?', at: 1 };
const FIRST_A: ChatMessage = {
  id: 'a1', role: 'tutor', text: 'Osmosis is water moving through a membrane.', at: 2, turnId: 't1',
};
const NEXT_Q: ChatMessage = { id: 'q2', role: 'student', text: 'And diffusion?', at: 3 };
const NEXT_A: ChatMessage = {
  id: 'a2', role: 'tutor', text: 'Diffusion is any substance spreading from high to low concentration.', at: 4, turnId: 't2',
};
const CARD: Card = {
  language: 'en',
  title: "You don't have to face this alone",
  message: 'Please talk to someone who can help.',
  helplines: [{ name: 'Tele-MANAS', number: '14416', what: 'Talk to a counsellor' }],
  trusted_adult: 'You can also talk to an adult you trust.',
  spoken: 'Tele-MANAS: one four four one six.',
};

// jsdom has no layout: a 600px scroller over 3000px of chat, with the word being read placed by `wordTop`.
let wordTop = 300;
function layout() {
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const word = this.hasAttribute('data-word-index');
    const top = word ? wordTop : 0;
    const height = word ? 20 : 600;
    return { top, bottom: top + height, height, left: 0, right: 0, width: 0, x: 0, y: top, toJSON: () => ({}) };
  });
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(3000);
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(600);
}

const scroller = (container: HTMLElement) => container.querySelector('[role="log"]')!.parentElement as HTMLElement;

function list(props: {
  messages: ChatMessage[];
  speakingId?: string | null;
  spokeToEnd?: string | null;
  spokenWord?: number;
  busy?: boolean;
  onReadingAway?: (line: string | null) => void;
  jumpToReading?: number;
  renderPractice?: Parameters<typeof MessageList>[0]['renderPractice'];
  speechNotice?: string | null;
}) {
  return (
    <MessageList
      conversationId="c"
      messages={props.messages}
      thinking={null}
      error={null}
      speechNotice={props.speechNotice ?? null}
      speakingId={props.speakingId ?? null}
      spokeToEnd={props.spokeToEnd ?? null}
      spokenWord={props.spokenWord ?? -1}
      busy={props.busy}
      onReadingAway={props.onReadingAway}
      jumpToReading={props.jumpToReading}
      renderPractice={props.renderPractice}
    />
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  wordTop = 300;
  layout();
  // Reduced motion makes each scroll land at once instead of over animation frames.
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('reduce'), addEventListener() {}, removeEventListener() {} }));
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('a new answer', () => {
  it('scrolls to the new answer, not the first answer in the chat', () => {
    const seen: string[] = [];
    Element.prototype.scrollIntoView = function (this: Element) {
      seen.push(this.textContent ?? '');
    };
    const { rerender } = render(list({ messages: [FIRST_Q, FIRST_A, NEXT_Q] }));
    seen.length = 0;
    rerender(list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, NEXT_A], busy: true }));
    expect(seen.at(-1)).toContain('Diffusion');
  });

  it('stays at its start when a notice shows up under it', () => {
    Element.prototype.scrollIntoView = () => undefined;
    const { container, rerender } = render(list({ messages: [FIRST_Q, FIRST_A, NEXT_Q] }));
    const box = scroller(container);
    rerender(list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, NEXT_A], busy: true }));
    box.scrollTop = 1200; // where the app put the answer's start; no scroll of the student's
    rerender(list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, NEXT_A], speechNotice: "Couldn't read this aloud." }));
    expect(box.scrollTop).toBe(1200);
  });

  it('brings a support card shown in place of an answer into view', () => {
    const seen: Element[] = [];
    Element.prototype.scrollIntoView = function (this: Element) {
      seen.push(this);
    };
    const cardOnly: ChatMessage = { id: 'a2', role: 'tutor', text: CARD.spoken, supportCard: CARD, at: 4 };
    const { rerender } = render(list({ messages: [FIRST_Q, FIRST_A, NEXT_Q] }));
    seen.length = 0;
    rerender(list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, cardOnly], busy: true }));
    expect(seen.at(-1)?.getAttribute('data-inspect')).toBe('SupportCard');
  });
});

describe('following the voice', () => {
  const speak = (word: number) => list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, NEXT_A], speakingId: 'a2', spokenWord: word });

  it('keeps following after a scroll the app made itself, like a Your turn card coming into view', () => {
    const { container, rerender } = render(speak(0));
    const box = scroller(container);
    box.scrollTop = 500;
    fireEvent.scroll(box);
    wordTop = 560;
    rerender(speak(3));
    act(() => vi.advanceTimersByTime(200));
    expect(box.scrollTop).toBeGreaterThan(500);
  });

  it('stops following once the student scrolls away, and picks up again when they scroll back', () => {
    const { container, rerender } = render(speak(0));
    const box = scroller(container);
    box.scrollTop = 500;
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    rerender(speak(3));
    act(() => vi.advanceTimersByTime(200));
    expect(box.scrollTop).toBe(500);

    fireEvent.wheel(box);
    wordTop = 300;
    fireEvent.scroll(box);
    wordTop = 560;
    rerender(speak(5));
    act(() => vi.advanceTimersByTime(200));
    expect(box.scrollTop).toBeGreaterThan(500);
  });
});

describe('after the student scrolled up while it was read', () => {
  const speak = (word: number) => list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, NEXT_A], speakingId: 'a2', spokenWord: word });

  it('follows again once the voice moves onto a line they cannot see', () => {
    const { container, rerender } = render(speak(0));
    const box = scroller(container);
    box.scrollTop = 500;
    fireEvent.wheel(box);
    wordTop = 520; // low, but still on screen
    fireEvent.scroll(box);
    act(() => vi.advanceTimersByTime(1000));
    rerender(speak(2)); // the same line: no reason to move
    act(() => vi.advanceTimersByTime(200));
    expect(box.scrollTop).toBe(500);
    rerender(speak(3));
    act(() => vi.advanceTimersByTime(200));
    expect(box.scrollTop).toBe(500);

    wordTop = 545; // the next line, into the faded edge over the mascot
    rerender(speak(4));
    act(() => vi.advanceTimersByTime(200));
    expect(box.scrollTop).toBeGreaterThan(500);
  });

  it('leaves them be when they scrolled the word out of view', () => {
    const { container, rerender } = render(speak(0));
    const box = scroller(container);
    box.scrollTop = 200;
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    act(() => vi.advanceTimersByTime(1000));
    wordTop = 930;
    rerender(speak(4));
    act(() => vi.advanceTimersByTime(200));
    expect(box.scrollTop).toBe(200);
  });

  it('waits while they are still scrolling', () => {
    const { container, rerender } = render(speak(0));
    const box = scroller(container);
    box.scrollTop = 500;
    fireEvent.wheel(box);
    wordTop = 520;
    fireEvent.scroll(box);
    wordTop = 590;
    rerender(speak(4));
    act(() => vi.advanceTimersByTime(200));
    expect(box.scrollTop).toBe(500);
  });
});

describe('when the newest answer finishes aloud', () => {
  const at = (speakingId: string | null, spokeToEnd: string | null = null, messages = [FIRST_Q, FIRST_A, NEXT_Q, NEXT_A]) =>
    list({ messages, speakingId, spokeToEnd, spokenWord: 0 });

  it('brings what is under it into view', () => {
    const { container, rerender } = render(at('a2'));
    const box = scroller(container);
    box.scrollTop = 1000;
    rerender(at(null, 'a2'));
    expect(box.scrollTop).toBe(2400);
  });

  it('stays put when the student stopped the voice to read by themselves', () => {
    const { container, rerender } = render(at('a2'));
    const box = scroller(container);
    box.scrollTop = 1000;
    rerender(at(null));
    expect(box.scrollTop).toBe(1000);
  });

  it('keeps the support card above the reply in view', () => {
    const reply: ChatMessage = { ...NEXT_A, text: "I'm sorry you feel this way.", supportCardAfter: CARD };
    const messages = [FIRST_Q, FIRST_A, NEXT_Q, reply];
    const { container, rerender } = render(at('a2', null, messages));
    const box = scroller(container);
    box.scrollTop = 1000;
    rerender(at(null, 'a2', messages));
    expect(box.scrollTop).toBe(1000);
  });

  it('stays put if the student had scrolled away', () => {
    const { container, rerender } = render(at('a2'));
    const box = scroller(container);
    box.scrollTop = 1000;
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    rerender(at(null, 'a2'));
    expect(box.scrollTop).toBe(1000);
  });

  it('stays put after Hear Again on an older answer', () => {
    const { container, rerender } = render(at('a1'));
    const box = scroller(container);
    box.scrollTop = 200;
    rerender(at(null, 'a1'));
    expect(box.scrollTop).toBe(200);
  });
});

describe('the bubble by the mascot', () => {
  const speak = (word: number, onReadingAway: (line: string | null) => void, jumpToReading = 0) =>
    list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, NEXT_A], speakingId: 'a2', spokenWord: word, onReadingAway, jumpToReading });

  it('gets the sentence being read once the student scrolls it out of view, and nothing when back', () => {
    const away = vi.fn();
    const { container } = render(speak(0, away));
    const box = scroller(container);
    box.scrollTop = 500;
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    expect(away).toHaveBeenLastCalledWith(expect.stringContaining('Diffusion is any substance'));

    fireEvent.wheel(box);
    wordTop = 300;
    fireEvent.scroll(box);
    expect(away).toHaveBeenLastCalledWith(null);
  });

  it('is not needed while the chat follows the voice', () => {
    const away = vi.fn();
    const { rerender } = render(speak(0, away));
    wordTop = 900;
    rerender(speak(3, away));
    act(() => vi.advanceTimersByTime(200));
    expect(away).not.toHaveBeenCalledWith(expect.any(String));
  });

  it('takes the student back to the word being read when tapped', () => {
    const away = vi.fn();
    const { container, rerender } = render(speak(0, away));
    const box = scroller(container);
    box.scrollTop = 500;
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    act(() => vi.advanceTimersByTime(1000));

    rerender(speak(0, away, 1));
    expect(box.scrollTop).toBeGreaterThan(500);
    expect(away).toHaveBeenLastCalledWith(null);
  });

  it('drops its phrase when the chat goes away, so it is not stale when the student comes back', () => {
    const away = vi.fn();
    const { container, unmount } = render(speak(0, away));
    const box = scroller(container);
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    expect(away).toHaveBeenLastCalledWith(expect.any(String));
    unmount();
    expect(away).toHaveBeenLastCalledWith(null);
  });

  it('shows the explanation in a Your turn card as the voice reads it', () => {
    const away = vi.fn();
    const asked: ChatMessage = { ...NEXT_A, text: 'Diffusion spreads things out.\n\nPractice question: what spreads faster in hot water?' };
    const { container } = render(list({
      messages: [FIRST_Q, FIRST_A, NEXT_Q, asked],
      speakingId: 'e2',
      spokenWord: 0,
      onReadingAway: away,
      renderPractice: () => (
        <div data-speaking="true">
          <MarkdownRenderer content="Hot water, because its particles move faster." spokenWord={0} />
        </div>
      ),
    }));
    const box = scroller(container);
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    expect(away).toHaveBeenLastCalledWith(expect.stringContaining('Hot water, because'));
  });

  it('moves on with the voice under a support card too', () => {
    const away = vi.fn();
    const reply: ChatMessage = {
      ...NEXT_A, text: "I'm sorry you feel this way. Please talk to an adult you trust.", supportCardAfter: CARD,
    };
    const at = (word: number) =>
      list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, reply], speakingId: 'a2', spokenWord: word, onReadingAway: away });
    const { container, rerender } = render(at(0));
    const box = scroller(container);
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    expect(away).toHaveBeenLastCalledWith(expect.stringContaining("I'm sorry"));
    act(() => vi.advanceTimersByTime(1000));
    rerender(at(7));
    act(() => vi.advanceTimersByTime(200));
    expect(away).toHaveBeenLastCalledWith(expect.stringContaining('Please talk'));
  });
});

describe('stopping the voice from away', () => {
  it('leaves the student where they were reading, even when something changes under them after', () => {
    const away = vi.fn();
    const at = (speakingId: string | null, speechNotice: string | null = null) =>
      list({ messages: [FIRST_Q, FIRST_A, NEXT_Q, NEXT_A], speakingId, spokenWord: 2, onReadingAway: away, speechNotice });
    const { container, rerender } = render(at('a2'));
    const box = scroller(container);
    box.scrollTop = 300;
    fireEvent.wheel(box);
    wordTop = 900;
    fireEvent.scroll(box);
    expect(away).toHaveBeenLastCalledWith(expect.any(String));

    rerender(at(null));
    act(() => vi.advanceTimersByTime(600));
    expect(box.scrollTop).toBe(300);
    rerender(at(null, 'The voice could not play.'));
    act(() => vi.advanceTimersByTime(600));
    expect(box.scrollTop).toBe(300);
  });
});
