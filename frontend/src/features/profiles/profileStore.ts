import React, { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { createProfile, fetchProfiles } from './profileApi';
import type { CreateProfileInput, UserProfile } from './profileTypes';

const ACTIVE_PROFILE_KEY = 'ai_tutor_active_profile_id';

export interface ProfileStoreContextType {
  profiles: UserProfile[];
  activeProfile: UserProfile | null;
  isLoading: boolean;
  setActiveProfile: (profile: UserProfile | null) => void;
  selectProfile: (profileId: string) => void;
  addProfile: (input: CreateProfileInput) => Promise<UserProfile>;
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

      const savedActiveId = localStorage.getItem(ACTIVE_PROFILE_KEY);
      if (savedActiveId) {
        const found = list.find((p) => p.id === savedActiveId);
        if (found) {
          setActiveProfileState(found);
        } else {
          setActiveProfileState(null);
          localStorage.removeItem(ACTIVE_PROFILE_KEY);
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
    if (profile) {
      localStorage.setItem(ACTIVE_PROFILE_KEY, profile.id);
    } else {
      localStorage.removeItem(ACTIVE_PROFILE_KEY);
    }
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

  const replaceProfile = (profile: UserProfile) => {
    setProfiles((prev) => prev.map((p) => (p.id === profile.id ? profile : p)));
    setActiveProfileState((active) => (active?.id === profile.id ? profile : active));
  };

  const removeProfile = (profileId: string) => {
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
