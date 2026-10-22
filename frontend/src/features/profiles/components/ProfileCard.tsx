import { Plus } from 'lucide-react';
import type { ButtonHTMLAttributes } from 'react';
import type { Animal } from '../../../shared/utils/animals';
import { Avatar } from './Avatar';
import styles from './ProfileCard.module.css'

type ProfileCardProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  name: string;
  animal: Animal;
  classNum?: number | string | null;
};

export function ProfileCard({ name, animal, classNum, className, type = 'button', ...rest }: ProfileCardProps) {
  return (
    <button type={type} className={[styles.card, styles.profile, className].filter(Boolean).join(' ')} data-inspect="ProfileCard" {...rest}>
      <Avatar animal={animal} />
      <div className={styles.info}>
        <span className={`h5 ${styles.name}`}>{name}</span>
        {classNum && (
          <span className={`caption ${styles.classLabel}`}>Class {classNum}</span>
        )}
      </div>
    </button>
  );
}

export function AddProfileCard({ className, type = 'button', ...rest }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type={type} className={[styles.card, styles.add, className].filter(Boolean).join(' ')} data-inspect="AddProfileCard" {...rest}>
      <Plus aria-hidden="true" />
      <span className="text weight-bold">New Profile</span>
    </button>
  )
}
