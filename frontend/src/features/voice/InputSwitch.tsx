import { Keyboard, Mic } from 'lucide-react';

import { Button } from '@/shared/components/Button';
import styles from '@/styles/voice.module.css';

import { voiceMessages } from './messages';

/** The way over from the mic to the text box, or back. */
export function InputSwitch({ to, onClick }: { to: 'typing' | 'speaking'; onClick: () => void }) {
  const { prompt, action } = to === 'typing' ? voiceMessages.typeInstead : voiceMessages.speakInstead;
  const Icon = to === 'typing' ? Keyboard : Mic;
  return (
    <div className={`text-sm ${styles.switch}`}>
      <span>{prompt}</span>
      <Button variant="text" icon={<Icon aria-hidden="true" />} onClick={onClick}>
        {action}
      </Button>
    </div>
  );
}
