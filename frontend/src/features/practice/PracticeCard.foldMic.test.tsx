// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

type TranscriptFn = (text: string) => void;

const micState = {
  status: 'idle' as 'idle' | 'starting' | 'listening' | 'stopping',
  generation: 0,
  lastCallback: null as TranscriptFn | null,
  lastSessionGen: 0,
  start: vi.fn(),
  stop: vi.fn(),
  cancel: vi.fn(),
};

vi.mock('../voice/useTranscriber', () => ({
  useTranscriber: (onTranscript: TranscriptFn) => {
    micState.lastCallback = onTranscript;
    return {
      status: micState.status,
      error: '',
      micElsewhere: false,
      start: () => {
        micState.start();
        micState.status = 'listening';
        micState.lastSessionGen = ++micState.generation;
      },
      stop: () => {
        micState.stop();
        micState.status = 'idle';
      },
      cancel: () => {
        micState.cancel();
        micState.generation += 1;
        micState.status = 'idle';
      },
    };
  },
}));

import PracticeCard from './PracticeCard';

function makeProps(overrides: Partial<Parameters<typeof PracticeCard>[0]> = {}) {
  return {
    cardId: 'card-1',
    question: 'Why does a ball fall?',
    onAnswer: vi.fn(async () => ({ right: false, answer: 'Gravity.', attempt_id: 'att-1' })),
    onExplain: vi.fn(),
    onSelfCheck: vi.fn(),
    onHint: vi.fn(async () => ({ hint: null, source: null })),
    isActiveTurn: false,
    collapseSignal: { seq: 0 },
    ...overrides,
  };
}

beforeEach(() => {
  micState.status = 'idle';
  micState.generation = 0;
  micState.lastCallback = null;
  micState.lastSessionGen = 0;
  micState.start.mockClear();
  micState.stop.mockClear();
  micState.cancel.mockClear();
});

afterEach(cleanup);

describe('PracticeCard stops its mic when folding (#161)', () => {
  it('cancels the mic, folds, ignores late speech, and keeps the trailing space in the draft on collapseSignal', () => {
    const props = makeProps();
    const { rerender } = render(<PracticeCard {...props} />);

    // Expand older card and type a half-written answer ending in a trailing space.
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    const box = screen.getByLabelText('Your answer') as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: 'The ball falls because ' } });

    // Start the card's mic.
    fireEvent.click(screen.getByRole('button', { name: 'Say your answer' }));
    const activeGen = micState.lastSessionGen;
    expect(micState.start).toHaveBeenCalledTimes(1);
    expect(micState.status).toBe('listening');

    // A new question or another card's answer increments collapseSignal.
    rerender(<PracticeCard {...props} collapseSignal={{ seq: 1 }} />);

    expect(micState.cancel).toHaveBeenCalledTimes(1);
    expect(micState.status).toBe('idle');
    expect(screen.getByRole('button', { expanded: false })).toBeTruthy();

    // Simulate a late transcript callback from the cancelled session (mirrors useTranscriber's live() guard).
    act(() => {
      if (micState.generation === activeGen) {
        micState.lastCallback?.('What is gravity?');
      }
    });

    // Reopen the card and confirm the exact half-written answer (including trailing space) is intact.
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    const reopened = screen.getByLabelText('Your answer') as HTMLTextAreaElement;
    expect(reopened.value).toBe('The ball falls because ');
  });

  it('does not re-cancel or re-fold when reopened and re-rendered with the same collapseSignal', () => {
    const props = makeProps();
    const { rerender } = render(<PracticeCard {...props} />);

    fireEvent.click(screen.getByRole('button', { expanded: false }));
    fireEvent.click(screen.getByRole('button', { name: 'Say your answer' }));
    rerender(<PracticeCard {...props} collapseSignal={{ seq: 1 }} />);
    expect(micState.cancel).toHaveBeenCalledTimes(1);

    // Reopen, start the mic again, and re-render with the same collapseSeq.
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    fireEvent.click(screen.getByRole('button', { name: 'Say your answer' }));
    rerender(<PracticeCard {...props} collapseSignal={{ seq: 1 }} question="Why does a ball fall?" />);

    expect(micState.cancel).toHaveBeenCalledTimes(1);
    expect(micState.status).toBe('listening');
    expect(screen.getByLabelText('Your answer')).toBeTruthy();
  });

  it('does not cancel the mic when collapseSignal targets another card via exceptId', () => {
    const props = makeProps({ cardId: 'card-1' });
    const { rerender } = render(<PracticeCard {...props} />);

    fireEvent.click(screen.getByRole('button', { expanded: false }));
    fireEvent.click(screen.getByRole('button', { name: 'Say your answer' }));
    rerender(<PracticeCard {...props} collapseSignal={{ seq: 1, exceptId: 'card-1' }} />);

    expect(micState.cancel).not.toHaveBeenCalled();
    expect(micState.status).toBe('listening');
    expect(screen.getByLabelText('Your answer')).toBeTruthy();
  });

  it('also cancels the mic and keeps the draft when the card stops being the active turn', () => {
    const props = makeProps({ isActiveTurn: true });
    const { rerender } = render(<PracticeCard {...props} />);

    const box = screen.getByLabelText('Your answer') as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: 'The ball falls because ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Say your answer' }));

    rerender(<PracticeCard {...props} isActiveTurn={false} />);

    expect(micState.cancel).toHaveBeenCalledTimes(1);
    expect(micState.status).toBe('idle');
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    expect((screen.getByLabelText('Your answer') as HTMLTextAreaElement).value).toBe(
      'The ball falls because ',
    );
  });

  it('folds cleanly when the mic is already idle', () => {
    const props = makeProps();
    const { rerender } = render(<PracticeCard {...props} />);

    fireEvent.click(screen.getByRole('button', { expanded: false }));
    expect(micState.status).toBe('idle');

    rerender(<PracticeCard {...props} collapseSignal={{ seq: 1 }} />);

    expect(micState.cancel).toHaveBeenCalledTimes(1);
    expect(micState.status).toBe('idle');
    expect(screen.getByRole('button', { expanded: false })).toBeTruthy();
  });
});
