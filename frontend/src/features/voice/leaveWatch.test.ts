import { describe, expect, it, vi } from 'vitest';

import { watchLeave } from './leaveWatch';

function pageWith(hidden = false) {
  const win = new EventTarget();
  const doc = Object.assign(new EventTarget(), { hidden });
  return { win, doc };
}

describe('watchLeave', () => {
  it('fires when the window loses focus', () => {
    const { win, doc } = pageWith();
    const onLeave = vi.fn();
    watchLeave(onLeave, win, doc);
    win.dispatchEvent(new Event('blur'));
    expect(onLeave).toHaveBeenCalledTimes(1);
  });

  it('fires when the page becomes hidden, not when it becomes visible', () => {
    const { win, doc } = pageWith(true);
    const onLeave = vi.fn();
    watchLeave(onLeave, win, doc);
    doc.dispatchEvent(new Event('visibilitychange'));
    expect(onLeave).toHaveBeenCalledTimes(1);
    doc.hidden = false;
    doc.dispatchEvent(new Event('visibilitychange'));
    expect(onLeave).toHaveBeenCalledTimes(1);
  });

  it('stops watching once unsubscribed', () => {
    const { win, doc } = pageWith();
    const onLeave = vi.fn();
    watchLeave(onLeave, win, doc)();
    win.dispatchEvent(new Event('blur'));
    expect(onLeave).not.toHaveBeenCalled();
  });
});
