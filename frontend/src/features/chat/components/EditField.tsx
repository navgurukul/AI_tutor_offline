import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type KeyboardEvent, type Ref } from 'react';
import styles from './EditField.module.css';

type Props = {
  value: string;
  onChange: (value: string) => void;
  // Enter, without Shift.
  onEnter: () => void;
  // True while the mic is adding words: they can't be typed over.
  readOnly?: boolean;
  inputRef?: Ref<HTMLTextAreaElement>;
  label: string;
};

// The field on the mascot's body on the empty chat: white words on its
// purple over one underline. Once the words run past one row, the field
// fills a deeper purple, so a longer question still reads as one box, and
// the underline becomes its rounded bottom edge (MOTION.md 5.8). It grows a
// row at a time, up to three.
export default function EditField({
  value,
  onChange,
  onEnter,
  readOnly = false,
  inputRef,
  label,
}: Props) {
  const field = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(inputRef, () => field.current as HTMLTextAreaElement, []);

  // More than one row: measured from the field itself, as the words wrap.
  const [rows, setRows] = useState(1);
  useLayoutEffect(() => {
    const box = field.current;
    if (!box) return;
    const row = parseFloat(getComputedStyle(box).lineHeight) || 32;
    setRows(Math.round(box.scrollHeight / row));
  }, [value]);

  // Words arriving from the mic stay in view.
  useEffect(() => {
    if (readOnly && field.current) field.current.scrollTop = field.current.scrollHeight;
  }, [readOnly, value]);

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      onEnter();
    }
  }

  return (
    <div
      className={[styles.field, rows > 1 && styles.multi].filter(Boolean).join(' ')}
      data-inspect="EditField"
    >
      <textarea
        ref={field}
        className={styles.input}
        rows={1}
        value={value}
        readOnly={readOnly}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        placeholder="Type your question"
        aria-label={label}
      />
    </div>
  );
}
