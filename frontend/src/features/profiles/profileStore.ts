import React, { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { writeStoredChatId } from '../chat/activeChatStorage';
import { createProfile, fetchProfiles, patchProfile, saveAboutMe, toUserProfile } from './profileApi';
import type { Profile, ProfileUpdate } from '../../api/types';
import type { AboutMeInput, CreateProfileInput, UserProfile } from './profileTypes';

export const ACTIVE_PROFILE_KEY = 'ai_tutor_active_profile_id';

function readStoredProfileId(): string | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage.getItem(ACTIVE_PROFILE_KEY) : null;
  } catch {
    return null;
  }
}

function writeStoredProfileId(profileId: string | null): void {
  try {
    if (typeof localStorage === 'undefined') return;
    if (profileId) {
      localStorage.setItem(ACTIVE_PROFILE_KEY, profileId);
    } else {
      localStorage.removeItem(ACTIVE_PROFILE_KEY);
    }
  } catch {
    // Ignore storage failures (e.g., private browsing quota or non-browser tests).
  }
}

export interface ProfileStoreContextType {
  profiles: UserProfile[];
  activeProfile: UserProfile | null;
  isLoading: boolean;
  setActiveProfile: (profile: UserProfile | null) => void;
  selectProfile: (profileId: string) => void;
  addProfile: (input: CreateProfileInput) => Promise<UserProfile>;
  // Saves what the active student told the tutor (null: they skipped), and marks it done.
  saveAbout: (about: AboutMeInput | null) => Promise<UserProfile | null>;
  // Changes the active student's profile (an undo, the preferences nudge answered).
  updateActive: (update: ProfileUpdate) => Promise<UserProfile | null>;
  // The profile as the backend now has it, after it learned or saved something itself.
  applyProfile: (profile: Profile) => void;
  // Puts a profile the backend changed in place of the old copy, in the list and as active.
  replaceProfile: (profile: UserProfile) => void;
  // Forgets a profile the backend deleted; if it was active, none is.
  removeProfile: (profileId: string) => void;
  refreshProfiles: () => Promise<void>;
  hasProfiles: boolean;
}

const ProfileContext = createContext<ProfileStoreContextType | null>(null);

export function ProfileProvider({ children }: { children: ReactNode }) {
  const [profiles, setProfiles] = useState<UserProfile[]>([]);
  const [activeProfile, setActiveProfileState] = useState<UserProfile | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const refreshProfiles = async () => {
    setIsLoading(true);
    try {
      const list = await fetchProfiles();
      setProfiles(list);

      const savedActiveId = readStoredProfileId();
      if (savedActiveId) {
        const found = list.find((p) => p.id === savedActiveId);
        if (found) {
          setActiveProfileState(found);
        } else {
          setActiveProfileState(null);
          writeStoredProfileId(null);
        }
      }
    } catch (err) {
      // The backend isn't reachable: no profiles to show yet.
      console.warn('Could not load the profiles from the backend:', err);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    void refreshProfiles();
  }, []);

  const setActiveProfile = (profile: UserProfile | null) => {
    setActiveProfileState(profile);
    writeStoredProfileId(profile?.id ?? null);
  };

  const selectProfile = (profileId: string) => {
    const found = profiles.find((p) => p.id === profileId);
    if (found) {
      setActiveProfile(found);
    }
  };

  const addProfile = async (input: CreateProfileInput): Promise<UserProfile> => {
    const created = await createProfile(input);
    setProfiles((prev) => [...prev, created]);
    setActiveProfile(created);
    return created;
  };

  const saveAbout = async (about: AboutMeInput | null): Promise<UserProfile | null> => {
    if (!activeProfile) return null;
    const updated = await saveAboutMe(activeProfile.id, about);
    setProfiles((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
    setActiveProfileState((current) => (current?.id === updated.id ? updated : current));
    return updated;
  };

  const replace = (updated: UserProfile) => {
    setProfiles((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
    setActiveProfileState((current) => (current?.id === updated.id ? updated : current));
  };

  const updateActive = async (update: ProfileUpdate): Promise<UserProfile | null> => {
    if (!activeProfile) return null;
    const updated = await patchProfile(activeProfile.id, update);
    replace(updated);
    return updated;
  };

  const applyProfile = (profile: Profile) => replace(toUserProfile(profile));

  const replaceProfile = (profile: UserProfile) => {
    setProfiles((prev) => prev.map((p) => (p.id === profile.id ? profile : p)));
    setActiveProfileState((active) => (active?.id === profile.id ? profile : active));
  };

  const removeProfile = (profileId: string) => {
    writeStoredChatId(profileId, null); // its saved open chat goes with it (review of #55)
    setProfiles((prev) => prev.filter((p) => p.id !== profileId));
    if (activeProfile?.id === profileId) setActiveProfile(null);
  };

  const value: ProfileStoreContextType = {
    profiles,
    activeProfile,
    isLoading,
    setActiveProfile,
    selectProfile,
    addProfile,
    saveAbout,
    updateActive,
    applyProfile,
    replaceProfile,
    removeProfile,
    refreshProfiles,
    hasProfiles: profiles.length > 0,
  };

  return React.createElement(ProfileContext.Provider, { value }, children);
}

export function useProfileStore(): ProfileStoreContextType {
  const context = useContext(ProfileContext);
  if (!context) {
    throw new Error('useProfileStore must be used within a ProfileProvider');
  }
  return context;
}
