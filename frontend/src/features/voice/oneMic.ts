// One dictation at a time. The Your turn card and the dock under the messages each have a mic:
// while one listens, the other waits, so two engines never record together.

type Listener = () => void;

let holder: object | null = null;
const listeners = new Set<Listener>();

function notify(): void {
  listeners.forEach((listener) => listener());
}

/** Takes the mic for `who`. False when another dictation has it. */
export function claimMic(who: object): boolean {
  if (holder !== null && holder !== who) return false;
  if (holder !== who) {
    holder = who;
    notify();
  }
  return true;
}

/** Gives the mic back, if `who` has it. */
export function releaseMic(who: object): void {
  if (holder !== who) return;
  holder = null;
  notify();
}

export function micHeldByOther(who: object): boolean {
  return holder !== null && holder !== who;
}

export function subscribeMic(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
