import type { LucideIcon } from 'lucide-react';
import type { Problem, Source } from '../../api/types';

export interface ChatSource {
  label: string;
  detail: string;
}

export type MessageRole = 'student' | 'tutor';

export interface ChatMessage {
  id: string;
  role: MessageRole;
  text: string;
  source?: ChatSource;
  rawSources?: Source[];
  // The backend's id for the turn a tutor answer belongs to: what Your turn answers.
  turnId?: string;
  // The model that wrote a tutor answer, such as "ollama:qwen3.5:2b-q4_K_M".
  model?: string;
  // Answered in this sitting, not loaded from the history: what the tutor may learn from.
  live?: boolean;
  small?: boolean;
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
