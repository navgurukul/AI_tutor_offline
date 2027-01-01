// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import PracticeCard from '../../practice/PracticeCard';
import { MessageComposer } from './MessageComposer';
import NowReading from './NowReading';

// While a Your turn card waits for an answer, the dock mascot sinks to its face with "Ask something
// new" under it. Hover (after a moment), focus or a tap brings it back up as normal; starting its
// mic folds the card away, keeping what the student wrote.

const start = vi.fn(async () => undefined);
// The mic's state and what it hears, set by each test.
const mic: { status: string; heard: (text: string) => void } = { status: 'idle', heard: () => undefined };
vi.mock('../../voice/useTranscriber', () => ({
  useTranscriber: (onTranscript: (text: string) => void) => {
    mic.heard = onTranscript;
    return {
    status: mic.status,
    error: '',
    start,
    stop: vi.fn(),
    cancel: vi.fn(),
    micElsewhere: false,
    };
  },
}));
vi.mock('../../../shared/components/Mascot', () => ({ default: () => <div /> }));

const none = () => undefined;
const dock = (container: HTMLElement) => container.querySelector<HTMLElement>('[class*="dockBody"]')!;
const mascot = (container: HTMLElement) => container.querySelector<HTMLElement>('[class*="dockMascot"] > div')!;
const isSunk = (container: HTMLElement) => /quiet/.test(dock(container).className);
const mouse = { pointerType: 'mouse' };

beforeEach(() => {
  vi.useFakeTimers();
  start.mockClear();
  mic.status = 'idle';
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('dock mascot while a Your turn card waits', () => {
  it('sinks with "Ask something new" and keeps "Tap to speak" for when it comes back', () => {
    const { container } = render(<MessageComposer onSend={none} quiet />);
    expect(isSunk(container)).toBe(true);
    expect(screen.getByText('Ask something new')).toBeTruthy();
    expect(screen.getByText('Tap to speak')).toBeTruthy();
  });

  it('comes back up after a moment of hover, and sinks when the pointer leaves', () => {
    const { container } = render(<MessageComposer onSend={none} quiet />);
    fireEvent.pointerEnter(mascot(container), mouse);
    expect(isSunk(container)).toBe(true);
    act(() => vi.advanceTimersByTime(200));
    expect(isSunk(container)).toBe(false);
    fireEvent.pointerLeave(dock(container), mouse);
    expect(isSunk(container)).toBe(true);
  });

  it('stays down when the pointer only passes over it', () => {
    const { container } = render(<MessageComposer onSend={none} quiet />);
    fireEvent.pointerEnter(mascot(container), mouse);
    act(() => vi.advanceTimersByTime(80));
    fireEvent.pointerLeave(dock(container), mouse);
    act(() => vi.advanceTimersByTime(200));
    expect(isSunk(container)).toBe(true);
  });

  it('comes up on a tap, and sinks at a tap anywhere else', () => {
    const { container } = render(<MessageComposer onSend={none} quiet />);
    fireEvent.pointerDown(mascot(container), { pointerType: 'touch' });
    expect(isSunk(container)).toBe(false);
    fireEvent.pointerDown(document.body, { pointerType: 'touch' });
    expect(isSunk(container)).toBe(true);
  });

  it('stays down when the pointer or a tap only reaches the empty strip beside it', () => {
    const { container } = render(<MessageComposer onSend={none} quiet />);
    fireEvent.pointerEnter(dock(container), mouse);
    act(() => vi.advanceTimersByTime(300));
    expect(isSunk(container)).toBe(true);
    fireEvent.pointerDown(dock(container), { pointerType: 'touch' });
    expect(isSunk(container)).toBe(true);
  });

  it('sinks again when the pointer moves off the mascot onto the empty strip before it rises', () => {
    const { container } = render(<MessageComposer onSend={none} quiet />);
    fireEvent.pointerOver(mascot(container), mouse);
    act(() => vi.advanceTimersByTime(80));
    fireEvent.pointerOver(dock(container), mouse);
    act(() => vi.advanceTimersByTime(300));
    expect(isSunk(container)).toBe(true);
  });

  it('sinks as soon as the pointer moves off the risen mascot onto the empty strip beside it', () => {
    const { container } = render(<MessageComposer onSend={none} quiet />);
    fireEvent.pointerOver(mascot(container), mouse);
    act(() => vi.advanceTimersByTime(200));
    expect(isSunk(container)).toBe(false);
    fireEvent.pointerOver(dock(container), mouse);
    expect(isSunk(container)).toBe(true);
  });

  it('comes up when the keyboard reaches its mic', () => {
    const { container } = render(<MessageComposer onSend={none} quiet />);
    act(() => screen.getByRole('button', { name: 'Speak your question' }).focus());
    expect(isSunk(container)).toBe(false);
  });

  it('tells the page when its mic starts, for a new question', () => {
    const onMicStart = vi.fn();
    render(<MessageComposer onSend={none} quiet onMicStart={onMicStart} />);
    fireEvent.click(screen.getByRole('button', { name: 'Speak your question' }));
    expect(onMicStart).toHaveBeenCalledOnce();
    expect(start).toHaveBeenCalledOnce();
  });

  it('is the plain dock when no card waits', () => {
    const { container } = render(<MessageComposer onSend={none} />);
    expect(isSunk(container)).toBe(false);
    expect(screen.queryByText('Ask something new')).toBeNull();
  });

  it('sinks again on the next waiting card after hovering, clicking the mic, moving away, and sending (#123)', () => {
    const onSend = vi.fn();
    const { container, rerender } = render(<MessageComposer onSend={onSend} quiet />);
    expect(isSunk(container)).toBe(true);

    fireEvent.pointerOver(mascot(container), mouse);
    act(() => vi.advanceTimersByTime(200));
    expect(isSunk(container)).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Speak your question' }));
    mic.status = 'listening';
    rerender(<MessageComposer onSend={onSend} quiet={false} />);

    // Pointer leaves while listening (when stepBack is false).
    fireEvent.pointerLeave(dock(container), mouse);

    act(() => mic.heard('what is gravity'));
    mic.status = 'idle';
    rerender(<MessageComposer onSend={onSend} quiet={false} />);
    act(() => vi.advanceTimersByTime(100));
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(onSend).toHaveBeenCalledWith('what is gravity', 'voice');

    // Next waiting card arrives without hovering again: mascot must sink back.
    rerender(<MessageComposer onSend={onSend} quiet />);
    expect(isSunk(container)).toBe(true);
  });

  it('resets stale hover when the dock is replaced by the text box before pointerLeave (#123)', () => {
    const onSend = vi.fn();
    const { container, rerender } = render(<MessageComposer onSend={onSend} quiet />);
    fireEvent.pointerOver(mascot(container), mouse);
    act(() => vi.advanceTimersByTime(200));
    expect(isSunk(container)).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: 'Speak your question' }));
    mic.status = 'listening';
    rerender(<MessageComposer onSend={onSend} quiet={false} />);
    act(() => mic.heard('why does ice float'));
    mic.status = 'idle';
    rerender(<MessageComposer onSend={onSend} quiet={false} />);
    act(() => vi.advanceTimersByTime(100));

    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    rerender(<MessageComposer onSend={onSend} quiet />);
    expect(isSunk(container)).toBe(true);
  });
});

describe('now reading player while a Your turn card waits (#132)', () => {
  const onStop = vi.fn();
  const onJump = vi.fn();
  const setup = () => {
    onStop.mockClear();
    onJump.mockClear();
    const view = render(
      <MessageComposer
        onSend={none}
        quiet
        nowReading={<NowReading line="Water moves from low to high concentration" onJump={onJump} onStop={onStop} />}
      />,
    );
    act(() => vi.advanceTimersByTime(400));
    return view;
  };

  it('stops the voice with the mouse, and the dock stays down so the button stays under the pointer', () => {
    const { container } = setup();
    const stop = screen.getByRole('button', { name: 'Stop reading' });
    fireEvent.pointerEnter(stop, mouse);
    act(() => vi.advanceTimersByTime(300));
    expect(isSunk(container)).toBe(true);
    fireEvent.pointerDown(stop, mouse);
    fireEvent.click(stop);
    expect(isSunk(container)).toBe(true);
    expect(onStop).toHaveBeenCalledOnce();
  });

  it('stops the voice with a tap', () => {
    const { container } = setup();
    const stop = screen.getByRole('button', { name: 'Stop reading' });
    fireEvent.pointerDown(stop, { pointerType: 'touch' });
    fireEvent.click(stop);
    expect(isSunk(container)).toBe(true);
    expect(onStop).toHaveBeenCalledOnce();
  });

  it('still takes the student back to the words on a tap of its text', () => {
    const { container } = setup();
    const line = screen.getByRole('button', { name: /go to where I'm reading/ });
    fireEvent.pointerDown(line, { pointerType: 'touch' });
    fireEvent.click(line);
    expect(isSunk(container)).toBe(true);
    expect(onJump).toHaveBeenCalledOnce();
  });

  it('keeps the risen mascot up when the pointer moves on from it to the player', () => {
    const { container } = setup();
    fireEvent.pointerOver(mascot(container), mouse);
    act(() => vi.advanceTimersByTime(200));
    fireEvent.pointerOver(screen.getByRole('button', { name: 'Stop reading' }), mouse);
    expect(isSunk(container)).toBe(false);
  });

  it('lets the mascot come up when the pointer moves on from the player to it', () => {
    const { container } = setup();
    fireEvent.pointerEnter(screen.getByRole('button', { name: 'Stop reading' }), mouse);
    act(() => vi.advanceTimersByTime(300));
    fireEvent.pointerOver(mascot(container), mouse);
    act(() => vi.advanceTimersByTime(200));
    expect(isSunk(container)).toBe(false);
  });
});

describe('Your turn card when the dock mic starts', () => {
  const card = (collapseSignal: number) => (
    <PracticeCard
      question="Which way does water move in osmosis?"
      collapseSignal={collapseSignal}
      onAnswer={async () => ({ attempt_id: 'a1', correct: null }) as never}
      onExplain={none}
      onSelfCheck={none}
      onHint={async () => ({ hint: '' }) as never}
    />
  );

  it('folds away and keeps the half-written answer for when it is opened again', () => {
    const { rerender } = render(card(0));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'towards the conc' } });
    rerender(card(1));
    expect(screen.queryByRole('textbox')).toBeNull();
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    expect((screen.getByRole('textbox') as HTMLTextAreaElement).value).toBe('towards the conc');
  });
});

describe('a spoken question cleared to nothing', () => {
  const openSpokenBox = (rerender: (ui: React.ReactElement) => void) => {
    fireEvent.click(screen.getByRole('button', { name: 'Speak your question' }));
    mic.status = 'listening';
    rerender(<MessageComposer onSend={none} />);
    act(() => mic.heard('how does osmosis happen in nature'));
    mic.status = 'idle';
    rerender(<MessageComposer onSend={none} />);
    act(() => vi.advanceTimersByTime(100));
    return screen.getByRole('textbox') as HTMLTextAreaElement;
  };

  it('goes back to the mascot and its mic when cleared while unfocused', () => {
    const { rerender } = render(<MessageComposer onSend={none} />);
    const box = openSpokenBox(rerender);
    expect(box.value).toBe('how does osmosis happen in nature');
    act(() => box.blur());
    fireEvent.change(box, { target: { value: '' } });
    // The box fades out first, then the mascot comes back.
    expect(screen.getByRole('textbox')).toBeTruthy();
    act(() => vi.advanceTimersByTime(300));
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.getByText('Tap to speak')).toBeTruthy();
  });

  it('stays open while focused so the student can type again, and goes back on blur (#123)', () => {
    const { rerender } = render(<MessageComposer onSend={none} />);
    const box = openSpokenBox(rerender);
    expect(document.activeElement).toBe(box);

    fireEvent.change(box, { target: { value: '' } });
    act(() => vi.advanceTimersByTime(1500));
    expect(screen.getByRole('textbox')).toBe(box);

    fireEvent.change(box, { target: { value: 'what is diffusion' } });
    act(() => vi.advanceTimersByTime(1500));
    expect((screen.getByRole('textbox') as HTMLTextAreaElement).value).toBe('what is diffusion');

    // Focusing an internal composer button does not close an empty box; blurring outside does.
    fireEvent.change(box, { target: { value: '' } });
    fireEvent.blur(box, { relatedTarget: screen.getByRole('button', { name: 'Speak your question' }) });
    act(() => vi.advanceTimersByTime(300));
    expect(screen.getByRole('textbox')).toBe(box);

    fireEvent.blur(box, { relatedTarget: null });
    act(() => vi.advanceTimersByTime(300));
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.getByText('Tap to speak')).toBeTruthy();
  });

  it('keeps the box for a question being typed', () => {
    render(<MessageComposer onSend={none} />);
    fireEvent.click(screen.getByRole('button', { name: /Type Your Question/ }));
    act(() => vi.advanceTimersByTime(1000));
    const box = screen.getByRole('textbox');
    fireEvent.change(box, { target: { value: 'what' } });
    fireEvent.change(box, { target: { value: '' } });
    expect(screen.getByRole('textbox')).toBeTruthy();
  });
});

describe('an earlier Your turn card opened again', () => {
  it('waits for its answer, so the dock steps back', () => {
    const onWaiting = vi.fn();
    render(
      <PracticeCard
        question="If a plant cell is kept in pure water, will water move in or out?"
        isActiveTurn={false}
        onWaiting={onWaiting}
        onAnswer={async () => ({ attempt_id: 'a1', correct: null }) as never}
        onExplain={none}
        onSelfCheck={none}
        onHint={async () => ({ hint: '' }) as never}
      />,
    );
    expect(onWaiting).toHaveBeenLastCalledWith(false);
    fireEvent.click(screen.getByRole('button', { expanded: false }));
    expect(onWaiting).toHaveBeenLastCalledWith(true);
  });
});
