import type { Animal } from '../../shared/utils/animals';
import type { PreferencesStatus } from '../../api/types';

export type ClassNum = 8 | 9 | 10 | 11 | 12;

export const classNums: ClassNum[] = [8, 9, 10, 11, 12];

export type ExplainStyle = 'short' | 'steps';

export interface PrivacyAnswer {
  version: string;
  choice: 'agreed' | 'skipped';
  answeredAt: number;
}

export interface UserProfile {
  id: string;
  name: string;
  animalId: string;
  classNum: ClassNum;
  createdAt: number;
  // What the student told the tutor: as the profile was made, in the first chat, or in passing
  // in a question (the online tutor learns it).
  interests: string[];
  hobbies: string[];
  favouriteGames: string[];
  moviePreferences: string[];
  preferencesStatus?: PreferencesStatus;
  explainStyle: ExplainStyle | null;
  // False until the first chat has asked what the student skipped making the profile.
  onboarded: boolean;
  // Study notes the online tutor learned from the student's words: "finds fractions hard".
  notes: string[];
  // The privacy points the student last answered (features/privacy); null until they do.
  privacy: PrivacyAnswer | null;
}

export interface AboutMeInput {
  interests: string[];
  hobbies?: string[];
  favouriteGames?: string[];
  moviePreferences?: string[];
  explainStyle: ExplainStyle | null;
  // Sent when About me changed them (a note taken out); left out, they stay.
  notes?: string[];
}

export interface CreateProfileInput {
  name: string;
  animalId: string;
  classNum: ClassNum;
  // Optional personalization preferences: what is skipped, the first chat can ask.
  interests?: string[];
  hobbies?: string[];
  favouriteGames?: string[];
  moviePreferences?: string[];
  explainStyle?: ExplainStyle | null;
}

export type { Animal, PreferencesStatus };
