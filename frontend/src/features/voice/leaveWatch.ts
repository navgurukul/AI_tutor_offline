/**
 * Calls `onLeave` when the student switches away: the window loses focus or the page is hidden.
 * Dictation uses it to stop the mic, so words said in another app are never heard.
 * Returns the function that stops watching.
 */
export function watchLeave(
  onLeave: () => void,
  win: EventTarget = window,
  doc: EventTarget & { hidden: boolean; hasFocus?: () => boolean } = document,
): () => void {
  // Focus moving into an iframe or DevTools blurs the window, but the page still has focus.
  const onBlur = () => {
    if (!doc.hasFocus?.()) onLeave();
  };
  const onVisibility = () => {
    if (doc.hidden) onLeave();
  };
  win.addEventListener('blur', onBlur);
  doc.addEventListener('visibilitychange', onVisibility);
  return () => {
    win.removeEventListener('blur', onBlur);
    doc.removeEventListener('visibilitychange', onVisibility);
  };
}
