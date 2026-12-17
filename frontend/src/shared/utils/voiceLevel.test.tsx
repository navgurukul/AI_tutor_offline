// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Mascot from '../components/Mascot';
import { clearVoiceLevelReader, mouthOpening, readVoiceLevel, setVoiceLevelReader } from './voiceLevel';

// The mascot's mouth follows how loud the tutor's voice is, instead of a fixed loop.

describe('mouth opening for a loudness', () => {
  it('is shut in silence and fully open at a loud syllable', () => {
    expect(mouthOpening(0)).toBe(0);
    expect(mouthOpening(0.01)).toBe(0);
    expect(mouthOpening(0.3)).toBe(1);
    expect(mouthOpening(0.5)).toBe(1);
  });

  it('opens further the louder the voice', () => {
    expect(mouthOpening(0.05)).toBeGreaterThan(0);
    expect(mouthOpening(0.1)).toBeGreaterThan(mouthOpening(0.05));
  });
});

describe('voice level', () => {
  it('is read from the playing voice, and gone once that player leaves', () => {
    const reader = () => 0.1;
    setVoiceLevelReader(reader);
    expect(readVoiceLevel()).toBe(0.1);
    clearVoiceLevelReader(() => 0);
    expect(readVoiceLevel()).toBe(0.1);
    clearVoiceLevelReader(reader);
    expect(readVoiceLevel()).toBeNull();
  });
});

describe('speaking mascot', () => {
  let frames: FrameRequestCallback[] = [];
  const nextFrames = (n: number) => {
    for (let i = 0; i < n; i++) {
      const due = frames;
      frames = [];
      due.forEach((frame) => frame(0));
    }
  };

  beforeEach(() => {
    frames = [];
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => frames.push(cb));
    vi.stubGlobal('cancelAnimationFrame', () => undefined);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  const mouthOf = (container: HTMLElement) => container.querySelector('ellipse') as SVGEllipseElement;

  it('opens its mouth with a loud voice and shuts it in a pause', () => {
    let level = 0.3;
    const reader = () => level;
    setVoiceLevelReader(reader);
    const { container } = render(<Mascot isSpeaking gaze={false} />);
    nextFrames(20);
    const mouth = mouthOf(container);
    expect(mouth.dataset.synced).toBe('');
    expect(mouth.style.transform).toMatch(/scale\(1\.0[78]\d*, 1\.0[45]\d*\)/);
    level = 0;
    nextFrames(30);
    expect(mouth.style.transform).toMatch(/scale\(0\.92\d*, 0\.25\d*\)/);
    clearVoiceLevelReader(reader);
  });

  it('keeps the plain talking loop when the voice cannot be measured', () => {
    const { container } = render(<Mascot isSpeaking gaze={false} />);
    nextFrames(5);
    const mouth = mouthOf(container);
    expect(mouth.dataset.synced).toBeUndefined();
    expect(mouth.style.transform).toBe('');
  });

  it('leaves the mouth alone when not speaking', () => {
    const reader = () => 0.18;
    setVoiceLevelReader(reader);
    const { container } = render(<Mascot gaze={false} />);
    nextFrames(5);
    expect(mouthOf(container).dataset.synced).toBeUndefined();
    expect(mouthOf(container).style.transform).toBe('');
    clearVoiceLevelReader(reader);
  });
});
