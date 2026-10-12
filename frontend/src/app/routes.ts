import { useCallback, useSyncExternalStore } from 'react';

/** The screens, by their address after the `#`. */
export type Route =
  | { name: 'start' }
  | { name: 'welcome' }
  | { name: 'profiles' }
  | { name: 'new-profile' }
  | { name: 'chat'; profileId: string; chatId: string | null }
  | { name: 'unknown' };

export const hashes = {
  welcome: '#/welcome',
  profiles: '#/profiles',
  newProfile: '#/profiles/new',
  /** A profile's new chat, or one of its chats. */
  chat: (profileId: string, chatId?: string | null) =>
    `#/profiles/${profileId}/chat${chatId ? `/${chatId}` : ''}`,
};

const HEX = '[0-9a-f]{32}';
const CHAT_HASH = new RegExp(`^#/profiles/(${HEX})/chat(?:/(${HEX}))?$`);

export function parseRoute(hash: string): Route {
  if (hash === '' || hash === '#' || hash === '#/') return { name: 'start' };
  if (hash === hashes.welcome) return { name: 'welcome' };
  if (hash === hashes.profiles) return { name: 'profiles' };
  if (hash === hashes.newProfile) return { name: 'new-profile' };
  const chat = CHAT_HASH.exec(hash);
  if (chat?.[1]) return { name: 'chat', profileId: chat[1], chatId: chat[2] ?? null };
  return { name: 'unknown' };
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
