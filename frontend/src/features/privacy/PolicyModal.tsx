import { X } from 'lucide-react';
import { useRef } from 'react';
import { createPortal } from 'react-dom';
import { useModal } from '../../shared/hooks/useModal';
import PolicyText from './PolicyText';
import styles from './Privacy.module.css';

type Props = { open: boolean; onClose: () => void };

// The full policy over the page: only its own body scrolls. Put on <body>, so scrolling over the
// scrim moves nothing underneath.
export default function PolicyModal({ open, onClose }: Props) {
  const scrim = useRef<HTMLDivElement>(null);
  useModal(scrim, open, onClose, 'first');

  if (!open) return null;
  return createPortal(
    <div
      className={styles.modalScrim}
      ref={scrim}
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className={styles.modal}
        role="dialog"
        aria-modal="true"
        aria-labelledby="policy-modal-title"
        data-inspect="PolicyModal"
      >
        <header className={styles.modalHeader}>
          <h2 id="policy-modal-title" className={styles.cardTitle}>
            Privacy policy
          </h2>
          <button type="button" className={styles.modalClose} onClick={onClose} aria-label="Close">
            <X aria-hidden="true" />
          </button>
        </header>
        <div className={styles.modalBody}>
          <PolicyText />
        </div>
      </div>
    </div>,
    document.body,
  );
}
