import { createSession as createBackendSession } from '../../api/endpoints/sessions';
import { askQuestion as streamTurn, type TurnEvent } from '../../api/endpoints/turns';
import { deleteEmpty, getJson } from '../../api/httpClient';
import type { Profile, Session } from '../../api/types';
import type { ChatItem } from './chatTypes';

const CHATS_STORAGE_KEY = 'ai_tutor_chats';

export { streamTurn };
export type { TurnEvent };

export async function createSession(profile: Profile): Promise<Session> {
  return createBackendSession(profile);
}

export async function listBackendSessions(): Promise<{ sessions: Session[] }> {
  return getJson<{ sessions: Session[] }>('/api/v1/sessions');
}

export async function deleteBackendSession(sessionId: string): Promise<void> {
  return deleteEmpty(`/api/v1/sessions/${sessionId}`);
}

export async function clearAllBackendSessions(): Promise<void> {
  return deleteEmpty('/api/v1/sessions');
}

export function loadSavedChats(): ChatItem[] {
  try {
    const raw = localStorage.getItem(CHATS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) return parsed as ChatItem[];
    return [];
  } catch {
    return [];
  }
}

export function saveChats(chats: ChatItem[]): void {
  try {
    localStorage.setItem(CHATS_STORAGE_KEY, JSON.stringify(chats));
  } catch (err) {
    console.error('Failed to save chats to storage', err);
  }
}
