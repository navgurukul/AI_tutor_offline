import { Button } from '../../components/Button';
import { StopIcon } from '../../components/icons';
import type { TranscriberStatus } from './useTranscriber';

interface MicButtonProps {
  status: TranscriberStatus;
  disabled?: boolean;
  onStart: () => void;
  onStop: () => void;
}

export function MicButton({ status, disabled = false, onStart, onStop }: MicButtonProps) {
  const busy = disabled || status === 'starting' || status === 'stopping';
  const listening = status === 'listening';
  return (
    <Button
      variant="quiet"
      type="button"
      disabled={busy}
      aria-label={status === 'starting' ? 'Starting…' : status === 'stopping' ? 'Finishing…' : listening ? 'Stop recording' : 'Speak'}
      aria-pressed={listening || status === 'stopping'}
      onClick={listening ? onStop : onStart}
    >
      {status === 'starting' ? 'Starting…' : status === 'stopping' ? 'Finishing…' : listening ? <><StopIcon /> Stop recording</> : 'Speak'}
    </Button>
  );
}
