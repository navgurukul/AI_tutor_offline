import type { LucideIcon } from 'lucide-react';
import type { Problem, Source, SupportCard } from '../../api/types';

export interface ChatSource {
  label: string;
  detail: string;
}

export type MessageRole = 'student' | 'tutor';

export interface ChatMessage {
  id: string;
  role: MessageRole;
  text: string;
  // Removable provisional-release UI: never included in speech or history.
  provisional?: string;
  previewMode?: boolean;
  source?: ChatSource;
  rawSources?: Source[];
  // Textbook pages were sent, and the online model said it used none: shown under the answer
  // in place of the book line (#139).
  notFromBooks?: boolean;
  // The backend's id for the turn a tutor answer belongs to: what Your turn answers.
  turnId?: string;
  // Set on student/tutor messages created when answering a PracticeCard inline.
  practiceTurnId?: string;
  // Latest saved practice attempt for a tutor turn with a PracticeCard.
  practiceAttempt?: { attemptId: string; reply?: string; selfCheck: 'got_it' | 'missed' | null };
  // The model that wrote a tutor answer, such as "ollama:qwen3.5:2b-q4_K_M".
  model?: string;
  // Answered in this sitting, not loaded from the history: what the tutor may learn from.
  live?: boolean;
  small?: boolean;
  // The crisis support card, shown instead of an answer. `text` is then what the voice reads.
  supportCard?: SupportCard;
  // The same card, shown under the answer: the model sensed distress. `text` is the answer.
  supportCardAfter?: SupportCard;
  // A guardrail took the model's answer back; `text` is the reply that replaced it.
  withdrawn?: boolean;
  // The answer is fading out, just before it is replaced.
  fading?: boolean;
  // Shown above the answer, once a chat: the question held personal details.
  note?: string;
  about?: string;
  plain?: boolean;
  simpler?: boolean;
  at: number;
}

export interface ChatItem {
  id: string;
  profileId: string;
  title: string;
  titled: boolean;
  messages: ChatMessage[];
  createdAt: number;
  updatedAt: number;
}

export type StepKind = 'ready' | 'search' | 'write';

export interface ThinkingStep {
  label: string;
  state: 'current' | 'done';
  kind?: StepKind;
  icon?: LucideIcon;
  doneIcon?: LucideIcon;
}

export interface ThinkingState {
  steps: ThinkingStep[];
  slow?: boolean;
}

export type ChatPhase = 'idle' | 'thinking' | 'answering';

export interface VoiceSettings {
  voiceOn: boolean;
  speed: 'normal' | 'slow';
}

export interface ChatError extends Problem {}
