import type { Animal } from '../../shared/utils/animals';

export type ClassNum = 8 | 9 | 10 | 11 | 12;

export const classNums: ClassNum[] = [8, 9, 10, 11, 12];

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
  // The privacy points the student last answered (features/privacy); null until they do.
  privacy: PrivacyAnswer | null;
}

export interface CreateProfileInput {
  name: string;
  animalId: string;
  classNum: ClassNum;
}

export type { Animal };
