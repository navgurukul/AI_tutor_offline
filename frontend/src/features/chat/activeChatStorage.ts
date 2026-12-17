// The chat each profile had open, kept across a reload (localStorage, one key per profile).
// Its own module so the profile store can clear it without importing the chat store.

export function activeChatStorageKey(profileId: string): string {
  return `ai_tutor_active_chat_${profileId}`;
}

export function readStoredChatId(profileId: string): string | null {
  try {
    return typeof localStorage !== 'undefined'
      ? localStorage.getItem(activeChatStorageKey(profileId))
      : null;
  } catch {
    return null;
  }
}

export function writeStoredChatId(profileId: string, chatId: string | null): void {
  try {
    if (typeof localStorage === 'undefined') return;
    const key = activeChatStorageKey(profileId);
    if (chatId) {
      localStorage.setItem(key, chatId);
    } else {
      localStorage.removeItem(key);
    }
  } catch {
    // Ignore storage failures (e.g., private browsing quota or non-browser tests).
  }
}
