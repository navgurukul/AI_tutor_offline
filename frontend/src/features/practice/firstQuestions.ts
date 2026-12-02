import type { ClassNum } from '../profiles/profileTypes';

/**
 * Questions a student can tap to start their first chat, from NCERT chapters of their class
 * (science and maths), so the tutor answers from their books. Shown once the first chat's
 * questions about them are answered.
 */
export const FIRST_QUESTIONS: Record<ClassNum, string[]> = {
  8: ['What is friction?', 'What is a force?', 'What are rational numbers?'],
  9: ['What is inertia?', 'What is a cell?', 'What is a polynomial?'],
  10: ['What is a chemical reaction?', 'How does light reflect?', 'What is a quadratic equation?'],
  11: ['What are Newton’s laws of motion?', 'What is the cell cycle?', 'What is a set in maths?'],
  12: ['What is electric charge?', 'What is a matrix?', 'How is DNA copied in a cell?'],
};

export function firstQuestions(classNum: ClassNum): string[] {
  return FIRST_QUESTIONS[classNum] ?? FIRST_QUESTIONS[9];
}
