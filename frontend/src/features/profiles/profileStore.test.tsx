// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { readStoredChatId, writeStoredChatId } from '../chat/activeChatStorage';
import { ProfileProvider, useProfileStore } from './profileStore';

vi.mock('./profileApi', () => ({
  fetchProfiles: vi.fn(async () => []),
  createProfile: vi.fn(),
  patchProfile: vi.fn(),
  saveAboutMe: vi.fn(),
  toUserProfile: vi.fn(),
}));

const wrapper = ({ children }: { children: ReactNode }) => <ProfileProvider>{children}</ProfileProvider>;

afterEach(() => {
  localStorage.clear();
});

describe('removeProfile', () => {
  it("clears the deleted profile's saved open chat and keeps the others", async () => {
    // Review of #55: ai_tutor_active_chat_<id> stayed in localStorage after a delete.
    writeStoredChatId('profile-1', 'session-abc');
    writeStoredChatId('profile-2', 'session-xyz');
    const { result } = renderHook(() => useProfileStore(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    act(() => result.current.removeProfile('profile-1'));

    expect(readStoredChatId('profile-1')).toBeNull();
    expect(readStoredChatId('profile-2')).toBe('session-xyz');
  });
});
