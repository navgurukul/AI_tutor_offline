import type { ButtonHTMLAttributes, ReactNode } from 'react';

import styles from '@/styles/components.module.css';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'outline' | 'ghost' | 'text';
  icon?: ReactNode;
  block?: boolean;
}

export function Button({
  variant = 'primary',
  icon,
  block = false,
  className,
  type = 'button',
  children,
  ...props
}: ButtonProps) {
  const classes = [styles.button, styles[variant], block && styles.block, className]
    .filter(Boolean)
    .join(' ');
  return (
    <button type={type} className={classes} {...props}>
      {icon}
      {children}
    </button>
  );
}
