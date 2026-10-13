import { postJson } from '../../api/http';
import type { CreateProfileInput, UserProfile } from './profileTypes';

const STORAGE_KEY = 'ai_tutor_profiles';

function generateId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return 'p_' + Math.random().toString(36).substring(2, 11) + Date.now().toString(36);
}

export function loadStoredProfiles(): UserProfile[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) return parsed as UserProfile[];
    return [];
  } catch {
    return [];
  }
}

export function saveStoredProfiles(profiles: UserProfile[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(profiles));
  } catch (err) {
    console.error('Failed to save profiles to localStorage', err);
  }
}

/** Fetch existing profiles */
export async function fetchProfiles(): Promise<UserProfile[]> {
  return loadStoredProfiles();
}

/** Fetch existing profile by ID */
export async function getProfile(id: string): Promise<UserProfile | null> {
  const profiles = loadStoredProfiles();
  return profiles.find((p) => p.id === id) ?? null;
}

/** Create a new profile and persist it */
export async function createProfile(input: CreateProfileInput): Promise<UserProfile> {
  const profiles = loadStoredProfiles();
  const newProfile: UserProfile = {
    id: generateId(),
    name: input.name.trim(),
    animalId: input.animalId,
    classNum: input.classNum,
    createdAt: Date.now(),
  };

  const updated = [...profiles, newProfile];
  saveStoredProfiles(updated);

  // Synchronize with backend session creation
  try {
    const backendGrade = Math.max(8, Math.min(12, input.classNum));
    await postJson('/api/v1/sessions', {
      profile: {
        grade: backendGrade,
        subject: 'science',
        display_name: newProfile.name,
      },
    });
  } catch (err) {
    // If backend is offline or starting up, local profile creation still succeeds
    console.warn('Backend session creation during profile creation failed:', err);
  }

  return newProfile;
}

/** Delete an existing profile */
export async function deleteProfile(id: string): Promise<void> {
  const profiles = loadStoredProfiles();
  const updated = profiles.filter((p) => p.id !== id);
  saveStoredProfiles(updated);
}
