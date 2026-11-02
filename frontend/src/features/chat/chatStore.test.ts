import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { savedLanguage } from './chatStore';

describe('savedLanguage', () => {
  beforeEach(() => {
    const saved = new Map([
      ['ai-tutor-language:asha', 'hi-IN'],
      ['ai-tutor-language:ravi', 'en-IN'],
      ['ai-tutor-language:odd', 'fr-FR'],
    ]);
    vi.stubGlobal('localStorage', { getItem: (key: string) => saved.get(key) ?? null });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('gives each student on a shared laptop the language they chose', () => {
    expect(savedLanguage('asha')).toBe('hi-IN');
    expect(savedLanguage('ravi')).toBe('en-IN');
  });

  it('starts in English: for a new student, with no student, or with anything unknown saved', () => {
    expect(savedLanguage('new')).toBe('en-IN');
    expect(savedLanguage(undefined)).toBe('en-IN');
    expect(savedLanguage('odd')).toBe('en-IN');
  });
});
