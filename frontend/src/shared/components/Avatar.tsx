import type { CSSProperties } from 'react';

import styles from '@/styles/components.module.css';

interface AvatarProps {
  emoji: string;
  /** A tint token from styles/tokens.css, such as `pink-tint`. */
  tint: string;
  size?: 'sm' | 'lg';
}

/** A placeholder: an emoji in a tinted circle, until the illustrated avatars arrive. */
export function Avatar({ emoji, tint, size = 'sm' }: AvatarProps) {
  const style: CSSProperties = { background: `var(--${tint})` };
  const sizeClass = size === 'lg' ? styles.avatarLg : styles.avatarSm;
  return (
    <span className={`${styles.avatar} ${sizeClass}`} style={style} aria-hidden="true">
      {emoji}
    </span>
  );
}
