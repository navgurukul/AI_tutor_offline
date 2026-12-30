// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import * as sessionsApi from '../../api/endpoints/sessions';
import * as turnsApi from '../../api/endpoints/turns';
import type { Source, SupportCard } from '../../api/types';
import * as profileStoreModule from '../profiles/profileStore';
import { ChatProvider, useChatStore } from './chatStore';

// The line under an answer as it streams in (#139). turnMessages covers the same after a reload.

vi.mock('./useOnline', () => ({
  useOnline: () => ({
    state: { switchable: true, enabled: true, online: true },
    setEnabled: () => undefined,
  }),
}));

const SOURCE = {
  chunk_id: 'c1', book_id: 'b', title: 'Class 9 Science, Ch 9: Force', grade: 9,
  subject: 'science', chapter: '9', heading: null, page_start: 116, page_end: 116, distance: 0.1,
} as unknown as Source;

const CARD = {
  language: 'en', title: 'T', message: 'M', helplines: [], spoken: 'Please talk to someone.',
} as unknown as SupportCard;

async function streamed(completed: object, card?: SupportCard) {
  vi.spyOn(turnsApi, 'askQuestion').mockImplementation(async function* () {
    const events = [
      { type: 'turn.started', data: { turn_id: 't1', session_id: 's1', profile_id: 'p1', new_session: true } },
      { type: 'retrieval.completed', data: { sources: [SOURCE] } },
      ...(card ? [{ type: 'support.card', data: { card, after_answer: true } }] : []),
      { type: 'answer.delta', data: { text: 'Inertia resists change.' } },
      { type: 'answer.completed', data: {
        turn_id: 't1', answer: 'Inertia resists change.', finish_reason: 'stop',
        model: 'openai_compat:deepseek-flash', sources: null, ...completed,
      } },
    ];
    for (const event of events) yield event as unknown as turnsApi.TurnEvent;
  });
  const { result } = renderHook(() => useChatStore(), { wrapper: ChatProvider });
  act(() => result.current.setVoiceSettings({ voiceOn: false }));
  await act(() => result.current.ask('What is inertia?', 'text'));
  await waitFor(() => expect(result.current.activeChat?.messages.at(-1)?.model).toBeTruthy());
  return result.current.activeChat!.messages.at(-1)!;
}

beforeEach(() => {
  localStorage.clear();
  const activeProfile = { id: 'p1', name: 'Asha', classNum: 9 };
  vi.spyOn(profileStoreModule, 'useProfileStore').mockReturnValue(
    { activeProfile } as unknown as ReturnType<typeof profileStoreModule.useProfileStore>,
  );
  vi.spyOn(turnsApi, 'primeTutor').mockResolvedValue(undefined as never);
  vi.spyOn(sessionsApi, 'listProfileSessions').mockResolvedValue({ sessions: [], has_more: false } as never);
  vi.spyOn(sessionsApi, 'listTurns').mockResolvedValue({ turns: [], has_more: false } as never);
  vi.spyOn(sessionsApi, 'listPractice').mockResolvedValue({ attempts: [], has_more: false } as never);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('the line under a streamed answer', () => {
  it('is "not from your textbook" when the model said it used no page', async () => {
    const answer = await streamed({ sources: [], not_from_books: true });

    expect(answer.notFromBooks).toBe(true);
    expect(answer.source).toBeUndefined();
  });

  it('is absent, with the pages kept, when the model did not say which it used', async () => {
    const answer = await streamed({ pages_unnamed: true });

    expect(answer.notFromBooks).toBeUndefined();
    expect(answer.source).toBeUndefined();
    expect(answer.rawSources).toEqual([SOURCE]);
  });

  it('is the book line when the model named a page', async () => {
    const answer = await streamed({ sources: [SOURCE] });

    expect(answer.source).toBeDefined();
    expect(answer.notFromBooks).toBeUndefined();
  });

  it('is absent under a reply with the support card', async () => {
    const answer = await streamed({ sources: [], not_from_books: true }, CARD);

    expect(answer.supportCardAfter).toEqual(CARD);
    expect(answer.notFromBooks).toBeUndefined();
  });
});
