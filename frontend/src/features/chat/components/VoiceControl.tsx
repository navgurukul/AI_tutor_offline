import { Gauge, Volume2, VolumeX } from 'lucide-react';
import Button from '../../../shared/components/Button';
import styles from './VoiceControl.module.css';

type Speed = 'normal' | 'slow'

type Props = {
  voiceOn: boolean
  speed: Speed
  onVoice: (on: boolean) => void
  onSpeed: (speed: Speed) => void
}

const speeds: { id: Speed; label: string }[] = [
  { id: 'normal', label: 'Normal' },
  { id: 'slow', label: 'Slow' },
]

// Whether new answers are read aloud, and how fast the tutor speaks. Speed only shows while the
// voice is on, as it changes nothing else.
export default function VoiceControl({ voiceOn, speed, onVoice, onSpeed }: Props) {
  return (
    <div className={styles.control} data-inspect="VoiceControl">
      <Button
        variant="ghost"
        className={voiceOn ? styles.voice : `${styles.voice} ${styles.voiceOff}`}
        icon={voiceOn ? <Volume2 aria-hidden="true" /> : <VolumeX aria-hidden="true" />}
        onClick={() => onVoice(!voiceOn)}
      >
        {voiceOn ? 'Voice On' : 'Voice Off'}
      </Button>
      {voiceOn && (
        <div className={styles.speeds} role="group" aria-label="Voice speed">
          <span className={styles.speedLabel} aria-hidden="true">
            <Gauge />
            Speed
          </span>
          {speeds.map((item) => (
            <button
              key={item.id}
              type="button"
              className={item.id === speed ? `${styles.speed} ${styles.selected}` : styles.speed}
              aria-pressed={item.id === speed}
              onClick={() => onSpeed(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
