import { describe, expect, it } from 'vitest';
import { messageListScrollTarget, spokenWordScrollResult, shouldUpdateTtsScroll, ttsScrollDuration, TtsScrollAnimator } from './messageListScroll';

describe('messageListScrollTarget', () => {
  const base = {
    conversationChanged: false,
    messageCountChanged: false,
    layoutStateChanged: false,
    generating: false,
    userScrolledAway: false,
  };

  it('shows a new answer at its start without following streamed text', () => {
    expect(messageListScrollTarget({
      ...base,
      messageCountChanged: true,
      generating: true,
      lastMessageRole: 'tutor',
    })).toBe('answer-start');
    expect(messageListScrollTarget({ ...base, generating: true })).toBeNull();
  });

  it('respects manual scrolling while generation continues', () => {
    expect(messageListScrollTarget({
      ...base,
      messageCountChanged: true,
      generating: true,
      lastMessageRole: 'tutor',
      userScrolledAway: true,
    })).toBeNull();
  });

  it('scrolls on conversation changes, sends, and intentional layout changes', () => {
    expect(messageListScrollTarget({ ...base, conversationChanged: true })).toBe('bottom');
    expect(messageListScrollTarget({
      ...base,
      messageCountChanged: true,
      lastMessageRole: 'student',
    })).toBe('bottom');
    expect(messageListScrollTarget({ ...base, layoutStateChanged: true })).toBe('bottom');
  });

  it('does not scroll for a highlighted word in the comfortable reading band', () => {
    expect(spokenWordScrollResult({
      containerTop: 100,
      containerHeight: 500,
      wordTop: 300,
      wordHeight: 20,
    })).toEqual({ shouldScroll: false, scrollDelta: 0 });
  });

  it('scrolls toward the upper-middle when the highlighted word leaves the viewport', () => {
    const result = spokenWordScrollResult({
      containerTop: 100,
      containerHeight: 500,
      wordTop: 650,
      wordHeight: 20,
    });
    expect(result.shouldScroll).toBe(true);
    expect(result.scrollDelta).toBeGreaterThan(0);
  });

  it('uses gradual bounded animation durations', () => {
    expect(ttsScrollDuration(20)).toBe(180);
    expect(ttsScrollDuration(200)).toBe(240);
    expect(ttsScrollDuration(1000)).toBe(520);
  });

  it('ignores repeated highlight targets within the scroll deadband', () => {
    expect(shouldUpdateTtsScroll(500, 510)).toBe(false);
    expect(shouldUpdateTtsScroll(500, 520)).toBe(true);
    expect(shouldUpdateTtsScroll(null, 500)).toBe(true);
  });

  it('updates an active animation instead of creating another frame animation', () => {
    const callbacks: FrameRequestCallback[] = [];
    let nextFrame = 1;
    let time = 0;
    const animator = new TtsScrollAnimator({
      requestFrame: (callback) => {
        callbacks.push(callback);
        return nextFrame++;
      },
      cancelFrame: () => undefined,
      now: () => time,
    });
    const container = {
      scrollTop: 0,
      scrollHeight: 1000,
      clientHeight: 400,
    } as HTMLElement;

    animator.moveTo(container, 300);
    expect(callbacks).toHaveLength(1);
    animator.moveTo(container, 360);
    expect(callbacks).toHaveLength(1);
  });

  it('applies the target immediately for reduced motion', () => {
    const animator = new TtsScrollAnimator({
      requestFrame: (callback) => {
        callback(0);
        return 1;
      },
      now: () => 0,
    });
    const container = {
      scrollTop: 0,
      scrollHeight: 1000,
      clientHeight: 400,
    } as HTMLElement;

    animator.moveTo(container, 300, true);
    expect(container.scrollTop).toBe(300);
  });

  it('keeps each successive playback target on the same animation', () => {
    const callbacks: FrameRequestCallback[] = [];
    const animator = new TtsScrollAnimator({
      requestFrame: (callback) => {
        callbacks.push(callback);
        return callbacks.length;
      },
      cancelFrame: () => undefined,
      now: () => 0,
    });
    const container = {
      scrollTop: 0,
      scrollHeight: 2000,
      clientHeight: 500,
    } as HTMLElement;

    animator.moveTo(container, 400);
    expect(animator.isAnimating()).toBe(true);
    animator.moveTo(container, 550);
    animator.moveTo(container, 700);
    expect(callbacks).toHaveLength(1);
    expect(animator.isAnimating()).toBe(true);
  });
});
