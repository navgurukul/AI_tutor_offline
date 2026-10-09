import type { ButtonHTMLAttributes } from 'react';

import styles from '@/styles/components.module.css';

interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** Icon-only, so this is what screen readers say and what the tooltip shows. */
  label: string;
  variant?: 'plain' | 'filled';
}

export function IconButton({
  label,
  variant = 'plain',
  className,
  type = 'button',
  ...props
}: IconButtonProps) {
  const classes = [styles.iconButton, variant === 'filled' && styles.iconFilled, className]
    .filter(Boolean)
    .join(' ');
  return <button type={type} className={classes} aria-label={label} title={label} {...props} />;
}
