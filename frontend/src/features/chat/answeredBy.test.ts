import { describe, expect, it } from 'vitest';

import { answeredBy } from './answeredBy';

describe('answeredBy', () => {
  it('names DeepSeek as online', () => {
    expect(answeredBy('openai_compat:deepseek-flash')).toBe('DeepSeek · online (deepseek-flash)');
  });

  it('names Ollama as on this laptop, keeping the tag', () => {
    expect(answeredBy('ollama:qwen3.5:2b-q4_K_M')).toBe('Ollama · on this laptop (qwen3.5:2b-q4_K_M)');
  });

  it('shows nothing for the hybrid id or no id', () => {
    expect(answeredBy('hybrid:openai_compat:deepseek-flash|ollama:qwen3.5:2b-q4_K_M')).toBeNull();
    expect(answeredBy(undefined)).toBeNull();
  });

  it('shows any other model id as it is', () => {
    expect(answeredBy('fake:scripted')).toBe('fake:scripted');
  });
});
