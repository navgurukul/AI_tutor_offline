/**
 * Which model wrote an answer, for developers: "DeepSeek · online" or "Ollama · on this laptop",
 * from the model id the backend records, such as "openai_compat:deepseek-flash". Null when the
 * id names no single model (an answer that never finished).
 */
export function answeredBy(model: string | undefined): string | null {
  if (!model || model.startsWith('hybrid:')) return null;
  const [engine, ...rest] = model.split(':');
  const name = rest.join(':');
  if (engine === 'openai_compat') {
    const brand = name.startsWith('deepseek') ? 'DeepSeek' : 'Online model';
    return `${brand} · online (${name})`;
  }
  if (engine === 'ollama') return `Ollama · on this laptop (${name})`;
  return model;
}
