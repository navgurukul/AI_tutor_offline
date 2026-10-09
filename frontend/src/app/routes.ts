import { useCallback, useSyncExternalStore } from 'react';

/** The screens, by their address after the `#`. */
export type Route = { name: 'new-chat' } | { name: 'chat'; chatId: string } | { name: 'unknown' };

export const NEW_CHAT_HASH = '#/chat';

export function chatHash(chatId: string): string {
  return `${NEW_CHAT_HASH}/${chatId}`;
}

const CHAT_HASH = /^#\/chat\/([0-9a-f]{32})$/;

export function parseRoute(hash: string): Route {
  if (hash === NEW_CHAT_HASH) return { name: 'new-chat' };
  const chatId = CHAT_HASH.exec(hash)?.[1];
  return chatId ? { name: 'chat', chatId } : { name: 'unknown' };
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener('hashchange', onChange);
  return () => window.removeEventListener('hashchange', onChange);
}

/** The screen the address names, and a way to move to another. */
export function useHashRoute() {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);

  const navigate = useCallback((to: string, { replace = false } = {}) => {
    if (window.location.hash === to) return;
    if (!replace) {
      window.location.hash = to;
      return;
    }
    // Swaps the address without a new history entry. That fires no hashchange, so send one.
    window.history.replaceState(null, '', to);
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  }, []);

  return { route: parseRoute(hash), navigate };
}
