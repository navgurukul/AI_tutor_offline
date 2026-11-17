import type { OnlineState } from '../useOnline';
import styles from './OnlineStatus.module.css';

type Props = {
  // Null: not known yet, and nothing is shown.
  state: OnlineState | null
  onToggle: (enabled: boolean) => void
}

type Look = { label: string; tone: 'online' | 'offline'; hint: string }

// The colour says who answers the next question: green DeepSeek, grey this laptop's Ollama.
function lookOf(state: OnlineState): Look {
  if (state.online) {
    return { label: 'Online', tone: 'online', hint: 'Answers come from DeepSeek' };
  }
  return {
    label: 'Offline',
    tone: 'offline',
    hint: state.enabled
      ? 'No internet: answers come from this laptop (Ollama)'
      : 'Switched off: answers come from this laptop (Ollama)',
  };
}

// The Online/Offline switch: green while DeepSeek answers, grey while Ollama does. It follows
// the internet by itself; tap to switch online answers off or back on.
export default function OnlineStatus({ state, onToggle }: Props) {
  if (state === null) return null;
  const look = lookOf(state);
  const className = `${styles.status} ${styles[look.tone]}`;
  const dot = <span className={styles.dot} aria-hidden="true" />;

  if (!state.switchable) {
    return (
      <div className={className} role="status" title={look.hint} data-inspect="OnlineStatus">
        {dot}
        Offline
      </div>
    );
  }
  return (
    <button
      type="button"
      className={`${className} ${styles.toggle} ${state.enabled ? styles.on : ''}`}
      role="switch"
      aria-checked={state.enabled}
      aria-label={`Online answers: ${state.enabled ? 'on' : 'off'}. ${look.hint}`}
      title={`${look.hint}. Tap to switch ${state.enabled ? 'off' : 'on'}.`}
      onClick={() => onToggle(!state.enabled)}
      data-inspect="OnlineStatus"
    >
      <span className={styles.track} aria-hidden="true">
        {dot}
      </span>
      {look.label}
    </button>
  );
}
