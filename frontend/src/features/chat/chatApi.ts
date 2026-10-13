import { createSession as createBackendSession } from '../../api/endpoints/sessions';
import { askQuestion as streamTurn, type TurnEvent } from '../../api/endpoints/turns';
import { deleteEmpty, getJson, send } from '../../api/httpClient';
import type { Profile, Session } from '../../api/types';
import type { ChatItem } from './chatTypes';

const CHATS_STORAGE_KEY = 'ai_tutor_chats';

export { streamTurn };
export type { TurnEvent };

export async function createSession(profile: Profile): Promise<Session> {
  return createBackendSession(profile);
}

export async function getBackendSession(sessionId: string): Promise<Session> {
  return getJson<Session>(`/api/v1/sessions/${sessionId}`);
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

export async function listTurns(sessionId: string): Promise<{ turns: unknown[] }> {
  return getJson<{ turns: unknown[] }>(`/api/v1/sessions/${sessionId}/turns`);
}

/** Split text into speakable chunks within the backend TTS limit (<= 600 chars). */
export function splitSpeechChunks(text: string, maxChars = 500): string[] {
  const trimmed = text.trim();
  if (!trimmed || trimmed.length <= maxChars) return trimmed ? [trimmed] : [];

  const sentences = trimmed.match(/[^.!?\n]+[.!?\n]+|[^.!?\n]+$/g) || [trimmed];
  const chunks: string[] = [];
  let current = '';

  for (const sentence of sentences) {
    if ((current + ' ' + sentence).trim().length <= maxChars) {
      current = (current + ' ' + sentence).trim();
    } else {
      if (current) chunks.push(current);
      if (sentence.length > maxChars) {
        let remaining = sentence;
        while (remaining.length > maxChars) {
          chunks.push(remaining.slice(0, maxChars));
          remaining = remaining.slice(maxChars);
        }
        current = remaining;
      } else {
        current = sentence.trim();
      }
    }
  }
  if (current) chunks.push(current);
  return chunks.filter(Boolean);
}

/** Synthesize speech using the backend offline Piper TTS endpoint (/api/v1/speech/tts). */
export async function synthesizeSpeech(
  text: string,
  speed: number = 1.0,
  turnId: string = 'unknown',
  chunkId: number = 1,
): Promise<Blob> {
  const response = await send('/api/v1/speech/tts', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'audio/wav',
      'X-Turn-Id': turnId || 'unknown',
      'X-Chunk-Id': String(chunkId),
    },
    body: JSON.stringify({
      text: text.slice(0, 600),
      speed,
    }),
  });
  return response.blob();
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
