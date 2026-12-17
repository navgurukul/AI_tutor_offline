// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import NowReading from './NowReading';

// The bubble by the mascot shows the sentence being read once the student scrolls away from it.

const LINE = 'Camphor turns straight into gas.';

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function bubble(line: string | null, handlers: Partial<Record<'onJump' | 'onStop', () => void>> = {}) {
  return <NowReading line={line} onJump={handlers.onJump ?? (() => undefined)} onStop={handlers.onStop ?? (() => undefined)} />;
}

describe('now reading bubble', () => {
  it('waits a moment before showing, so a quick scroll past does not flash it', () => {
    const { rerender } = render(bubble(LINE));
    expect(screen.queryByText(LINE)).toBeNull();
    rerender(bubble(null));
    act(() => vi.advanceTimersByTime(400));
    expect(screen.queryByText(LINE)).toBeNull();

    rerender(bubble(LINE));
    act(() => vi.advanceTimersByTime(400));
    expect(screen.getByText(LINE)).toBeTruthy();
  });

  it('goes back to the words when tapped, and stops the voice from its button', () => {
    const onJump = vi.fn();
    const onStop = vi.fn();
    render(bubble(LINE, { onJump, onStop }));
    act(() => vi.advanceTimersByTime(400));
    fireEvent.click(screen.getByText(LINE));
    fireEvent.click(screen.getByRole('button', { name: 'Stop reading' }));
    expect(onJump).toHaveBeenCalledOnce();
    expect(onStop).toHaveBeenCalledOnce();
  });

  it('moves on to the next phrase as the voice does', () => {
    const { rerender } = render(bubble('So the cold you feel…'));
    act(() => vi.advanceTimersByTime(400));
    rerender(bubble('…is really heat leaving.'));
    expect(screen.getByText('…is really heat leaving.')).toBeTruthy();
  });

  it('fades out when the student is back at the words, or the voice stops', () => {
    const { rerender } = render(bubble(LINE));
    act(() => vi.advanceTimersByTime(400));
    rerender(bubble(null));
    expect(screen.getByText(LINE)).toBeTruthy();
    act(() => vi.advanceTimersByTime(250));
    expect(screen.queryByText(LINE)).toBeNull();
  });
});
