import type { Animal } from '../../shared/utils/animals';

export type ClassNum = 6 | 7 | 8 | 9 | 10 | 11 | 12;

export const classNums: ClassNum[] = [6, 7, 8, 9, 10, 11, 12];

export interface UserProfile {
  id: string;
  name: string;
  animalId: string;
  classNum: ClassNum;
  createdAt: number;
}

export interface CreateProfileInput {
  name: string;
  animalId: string;
  classNum: ClassNum;
}

export type { Animal };
