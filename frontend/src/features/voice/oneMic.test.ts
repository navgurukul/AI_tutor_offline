import { afterEach, describe, expect, it, vi } from 'vitest';

import { claimMic, micHeldByOther, releaseMic, subscribeMic } from './oneMic';

const card = {};
const dock = {};

describe('one mic at a time', () => {
  afterEach(() => {
    releaseMic(card);
    releaseMic(dock);
  });

  it('lets one dictation have the mic, and the other waits until it is given back', () => {
    expect(claimMic(card)).toBe(true);
    expect(micHeldByOther(dock)).toBe(true);
    expect(micHeldByOther(card)).toBe(false);
    expect(claimMic(dock)).toBe(false);

    releaseMic(card);
    expect(micHeldByOther(dock)).toBe(false);
    expect(claimMic(dock)).toBe(true);
  });

  it('ignores a release from a dictation that does not have the mic', () => {
    claimMic(card);
    releaseMic(dock);
    expect(micHeldByOther(dock)).toBe(true);
  });

  it('tells the mics when it is taken and given back, so the other one shows as busy', () => {
    const changed = vi.fn();
    const unsubscribe = subscribeMic(changed);

    claimMic(card);
    claimMic(card);
    releaseMic(card);
    expect(changed).toHaveBeenCalledTimes(2);

    unsubscribe();
    claimMic(dock);
    expect(changed).toHaveBeenCalledTimes(2);
  });
});
