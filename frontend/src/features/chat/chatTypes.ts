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

// BCP 47 tags, as the API takes them: what the student asks in and reads.
export type ChatLanguage = 'en-IN' | 'hi-IN';

export interface VoiceSettings {
  voiceOn: boolean;
  speed: 'normal' | 'slow';
}

export interface ChatError extends Problem {}
