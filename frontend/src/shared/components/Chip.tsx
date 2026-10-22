import type { ButtonHTMLAttributes, ReactNode } from 'react'
import styles from './Chip.module.css'

type ChipProps = ButtonHTMLAttributes<HTMLButtonElement> & { icon?: ReactNode }

export function Chip({ icon, className, children, type = 'button', ...rest }: ChipProps) {
  return (
    <button type={type} className={[styles.chip, className].filter(Boolean).join(' ')} data-inspect="Chip" {...rest}>
      {icon}
      <span className={styles.label}>{children}</span>
    </button>
  )
}

type ClassChipProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> & {
  classNum?: number;
  selected?: boolean;
  children?: ReactNode;
};

// One colour per class, from the illustration shade pairs.
const bookColours: Record<number, { '--book': string; '--book-deep': string; '--book-edge': string }> = {
  8: { '--book': 'var(--orange)', '--book-deep': '#E06A00', '--book-edge': 'var(--orange-soft, #FFF6EC)' },
  9: { '--book': 'var(--blue)', '--book-deep': '#4766D6', '--book-edge': 'var(--blue-soft, #F1F5FD)' },
  10: { '--book': 'var(--green)', '--book-deep': '#559A00', '--book-edge': 'var(--green-soft, #F2F9E9)' },
  11: { '--book': 'var(--coral)', '--book-deep': '#E5503F', '--book-edge': 'var(--coral-soft, #FFF0ED)' },
  12: { '--book': 'var(--pink)', '--book-deep': 'var(--pink-deep, #C4005A)', '--book-edge': 'var(--pink-tint, #FFE3EE)' },
};

// The class picker in profile step 3: each class is a flat standing book in
// the shelf's style (MOTION.md 6), with the class number on its label.
export function ClassChip({ classNum, selected = false, className, style, children, type = 'button', ...rest }: ClassChipProps) {
  const num = classNum ?? (typeof children === 'number' ? children : parseInt(String(children).replace(/\D/g, ''), 10) || 8);
  const classes = [styles.classChip, selected && styles.selected, className].filter(Boolean).join(' ');
  const colors = bookColours[num] ?? bookColours[8];
  return (
    <button
      type={type}
      className={classes}
      style={{ ...(colors as Record<string, string>), ...style }}
      aria-pressed={selected}
      aria-label={`Class ${num}`}
      data-inspect="ClassChip"
      {...rest}
    >
      <span className={styles.plate} aria-hidden="true">
        <span className={styles.plateWord}>Class</span>
        <span className={styles.plateNumber}>{num}</span>
      </span>
    </button>
  );
}
