import styles from './OnlineStatus.module.css';

type Props = {
  // True: the next answer comes from the online model; false: from the laptop's. Null: not known yet.
  online: boolean | null
}

// A green dot while the tutor answers online, a grey one while it answers on the laptop.
export default function OnlineStatus({ online }: Props) {
  if (online === null) return null;
  const label = online ? 'Online' : 'Offline';
  return (
    <div
      className={`${styles.status} ${online ? styles.online : styles.offline}`}
      role="status"
      aria-label={online ? 'Online: answers come from DeepSeek' : 'Offline: answers come from this laptop'}
      title={online ? 'Answers come from DeepSeek' : 'Answers come from this laptop (Ollama)'}
      data-inspect="OnlineStatus"
    >
      <span className={styles.dot} aria-hidden="true" />
      {label}
    </div>
  );
}
