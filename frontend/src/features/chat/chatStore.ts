import React, { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { createSession, listProfileSessions, listTurns } from '../../api/endpoints/sessions';
import { askQuestion } from '../../api/endpoints/turns';
import { ApiError, toProblem } from '../../api/http';
import type { Problem, Profile, Session, Source, Turn } from '../../api/types';
import { useProfileStore } from '../profiles/profileStore';
import { BrowserAudioPlayer, SpeechPipeline, type SpokenChunk } from './speechPipeline';
import { countAnswerWords } from '../../shared/utils/answerText';
import type { ChatItem, ChatMessage, ChatPhase, ChatSource, ThinkingState, VoiceSettings } from './chatTypes';

// Messages of the chat being started: it has no id until its first question makes it.
const NEW_CHAT = '';

function generateId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return 'msg_' + Math.random().toString(36).substring(2, 9) + Date.now().toString(36);
}

function formatSource(source: Source): ChatSource {
  const chapterPart = source.chapter ? `Ch ${source.chapter} · ` : '';
  const pagePart = source.page_start === source.page_end ? `p. ${source.page_start}` : `pp. ${source.page_start}–${source.page_end}`;
  return {
    label: `NCERT · Class ${source.grade} ${source.subject} · ${chapterPart}${pagePart}`,
    detail: `${source.title} · ${source.heading} · ${pagePart}`,
  };
}

/** A turn from the history as the question and answer the conversation shows. */
function turnMessages(turn: Turn): ChatMessage[] {
  const at = Date.parse(turn.created_at);
  const messages: ChatMessage[] = [{ id: `${turn.turn_id}:question`, role: 'student', text: turn.question, at }];
  if (turn.answer) {
    const [first] = turn.sources;
    messages.push({
      id: turn.turn_id,
      role: 'tutor',
      text: turn.answer,
      source: first ? formatSource(first) : undefined,
      rawSources: turn.sources,
      at: turn.completed_at ? Date.parse(turn.completed_at) : at,
    });
  }
  return messages;
}

function toChatItem(session: Session, messages: ChatMessage[] | undefined): ChatItem {
  // Named by its first question, on one line.
  const title = (session.preview ?? '').replace(/\s+/g, ' ').trim();
  return {
    id: session.session_id,
    profileId: session.profile_id ?? '',
    title: title || 'New chat',
    titled: title !== '',
    messages: messages ?? [],
    createdAt: Date.parse(session.created_at),
    updatedAt: Date.parse(session.updated_at),
  };
}

export interface ChatStoreContextType {
  chats: ChatItem[];
  activeChatId: string | null;
  activeChat: ChatItem | null;
  phase: ChatPhase;
  thinking: ThinkingState | null;
  error: Problem | null;
  voiceSettings: VoiceSettings;
  speakingId: string | null;
  spokenWord: number;
  openChat: (id: string | null) => void;
  newChat: () => void;
  ask: (question: string, inputMode?: 'text' | 'voice') => Promise<void>;
  stop: () => void;
  dismissError: () => void;
  setVoiceSettings: (settings: Partial<VoiceSettings>) => void;
  speak: (message: ChatMessage) => void;
  stopSpeaking: () => void;
}

const ChatContext = createContext<ChatStoreContextType | null>(null);

export function ChatProvider({ children }: { children: ReactNode }) {
  const { activeProfile } = useProfileStore();
  // The profile's chats, most recently active first, as the API lists them.
  const [sessions, setSessions] = useState<Session[]>([]);
  // Each chat's conversation, loaded from its history when it is first opened.
  const [messages, setMessages] = useState<Record<string, ChatMessage[]>>({});
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [phase, setPhase] = useState<ChatPhase>('idle');
  const [thinking, setThinking] = useState<ThinkingState | null>(null);
  const [error, setError] = useState<Problem | null>(null);
  const [voiceSettings, setVoiceSettingsState] = useState<VoiceSettings>({
    voiceOn: true,
    speed: 'normal',
  });
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const [spokenWord, setSpokenWord] = useState<number>(-1);

  const runningController = useRef<AbortController | null>(null);
  const speechRef = useRef<SpeechPipeline | null>(null);
  const tickerRef = useRef<number | null>(null);
  // Answers from a profile that is no longer active are dropped.
  const profileIdRef = useRef<string | null>(null);
  profileIdRef.current = activeProfile?.id ?? null;

  // A chat whose first question never got an answer started has nothing to show.
  const chats = sessions
    .filter((session) => session.turn_count > 0 || session.session_id === activeChatId)
    .map((session) => toChatItem(session, messages[session.session_id]));
  const activeChat = activeChatId
    ? (chats.find((c) => c.id === activeChatId) ?? null)
    : messages[NEW_CHAT]?.length && activeProfile
      ? {
          id: NEW_CHAT,
          profileId: activeProfile.id,
          title: 'New chat',
          titled: false,
          messages: messages[NEW_CHAT],
          createdAt: Date.now(),
          updatedAt: Date.now(),
        }
      : null;

  const updateMessages = (key: string, change: (list: ChatMessage[]) => ChatMessage[]) => {
    setMessages((prev) => ({ ...prev, [key]: change(prev[key] ?? []) }));
  };

  /** The profile's chats: those saved in the backend's history and those of this run. */
  const refreshSessions = async (profileId: string) => {
    try {
      const { sessions: list } = await listProfileSessions(profileId, 100);
      if (profileIdRef.current === profileId) setSessions(list);
    } catch (err) {
      if (profileIdRef.current !== profileId) return;
      // A profile made in this browser, with no chats yet: the backend doesn't know it.
      if (err instanceof ApiError && err.problem.code === 'PROFILE_NOT_FOUND') setSessions([]);
      else setError(toProblem(err));
    }
  };

  /** Loads a chat's questions and answers from its history, oldest first. */
  const loadHistory = async (profileId: string, sessionId: string) => {
    try {
      const { turns } = await listTurns(sessionId, 100);
      if (profileIdRef.current !== profileId) return;
      setMessages((prev) => ({ ...prev, [sessionId]: turns.flatMap(turnMessages) }));
    } catch (err) {
      if (profileIdRef.current === profileId) setError(toProblem(err));
    }
  };

  // A different profile: its own chat list, and a fresh new chat.
  useEffect(() => {
    runningController.current?.abort();
    setSessions([]);
    setMessages({});
    setActiveChatId(null);
    setPhase('idle');
    setThinking(null);
    setError(null);
    stopSpeaking();
    if (activeProfile) void refreshSessions(activeProfile.id);
  }, [activeProfile?.id]);

  const setVoiceSettings = (update: Partial<VoiceSettings>) => {
    setVoiceSettingsState((prev) => ({ ...prev, ...update }));
    if (update.voiceOn === false) {
      stopSpeaking();
    }
  };

  const openChat = (id: string | null) => {
    stopSpeaking();
    if (runningController.current) {
      runningController.current.abort();
    }
    setActiveChatId(id);
    setPhase('idle');
    setThinking(null);
    setError(null);
    if (id && activeProfile && messages[id] === undefined) void loadHistory(activeProfile.id, id);
  };

  // Nothing is made yet: the first question makes the chat.
  const newChat = () => {
    openChat(null);
    setMessages((prev) => ({ ...prev, [NEW_CHAT]: [] }));
  };

  const dismissError = () => setError(null);

  const stopTicker = () => {
    if (tickerRef.current !== null) {
      clearInterval(tickerRef.current);
      tickerRef.current = null;
    }
  };

  const stopSpeaking = () => {
    speechRef.current?.cancel();
    speechRef.current = null;
    stopTicker();
    setSpeakingId(null);
    setSpokenWord(-1);
  };

  /** Offline Piper speech for one answer, as on dev (useTurn): text is split into sentences,
   * each synthesized by the backend and played in order while the answer is still streaming.
   * A new answer owns playback, so whatever is still playing stops. */
  const startSpeech = (messageId: string): SpeechPipeline => {
    stopSpeaking();
    let nextWord = 0;
    const pipeline = new SpeechPipeline({
      player: new BrowserAudioPlayer(),
      speed: voiceSettings.speed === 'slow' ? 0.85 : 1.0,
      onMetric: (metric) => {
        if (!import.meta.env.DEV) return;
        console.info(
          JSON.stringify({
            event: metric.name,
            turn_id: metric.turnId,
            chunk_id: metric.chunkId,
            timestamp_ms: metric.at,
            ...(metric.value === undefined ? {} : { queue_depth: metric.value }),
          }),
        );
      },
      onChunkStart: (chunk: SpokenChunk) => {
        if (speechRef.current !== pipeline) return;
        // Clips play in order, so each one starts where the previous one's words ended.
        const words = countAnswerWords(chunk.text);
        const startWord = nextWord;
        nextWord += words;
        stopTicker();
        const started = performance.now();
        setSpeakingId(messageId);
        const follow = () => {
          const elapsed = performance.now() - started;
          // Past the end of this clip with no next one started: the voice has finished.
          if (elapsed > chunk.durationMs + 300) {
            stopTicker();
            setSpeakingId(null);
            setSpokenWord(-1);
            return;
          }
          const progress = chunk.durationMs > 0 ? elapsed / chunk.durationMs : 1;
          setSpokenWord(startWord + Math.max(0, Math.min(words - 1, Math.floor(progress * words))));
        };
        follow();
        tickerRef.current = window.setInterval(follow, 80);
      },
    });
    speechRef.current = pipeline;
    // Called from the student's tap or Enter, so the browser lets the audio play.
    pipeline.startFromUserGesture();
    return pipeline;
  };

  /** Reads an answer aloud again ("Hear again"). */
  const speak = (message: ChatMessage) => {
    if (!voiceSettings.voiceOn || !message.text.trim()) {
      stopSpeaking();
      return;
    }
    const pipeline = startSpeech(message.id);
    pipeline.beginTurn(message.id);
    void pipeline
      .push(message.text)
      .then(() => pipeline.finishResponse())
      .catch(() => undefined);
  };

  const stop = () => {
    if (runningController.current) {
      runningController.current.abort();
      runningController.current = null;
    }
    setPhase('idle');
    setThinking(null);
  };

  const ask = async (question: string, inputMode: 'text' | 'voice' = 'text') => {
    const text = question.trim();
    if (!text || !activeProfile || phase !== 'idle') return;
    const profileId = activeProfile.id;

    stopSpeaking();
    setError(null);

    const controller = new AbortController();
    runningController.current = controller;

    // Where this question's messages go. A new chat gets its id from turn.started.
    let chatKey = activeChatId ?? NEW_CHAT;
    const studentMsg: ChatMessage = {
      id: generateId(),
      role: 'student',
      text,
      at: Date.now(),
    };
    updateMessages(chatKey, (list) => [...list, studentMsg]);

    setPhase('thinking');
    setThinking({
      steps: [{ label: 'Looking in your textbook', state: 'current' }],
      slow: false,
    });

    const tutorMsgId = generateId();
    // Speech starts with the first sentence, while the rest of the answer is still streaming.
    const speech = voiceSettings.voiceOn ? startSpeech(tutorMsgId) : null;
    let accumulatedText = '';
    let retrievedSource: ChatSource | undefined;
    let rawSources: Source[] | undefined;

    const showAnswer = () => {
      const answer: ChatMessage = {
        id: tutorMsgId,
        role: 'tutor',
        text: accumulatedText,
        source: retrievedSource,
        rawSources,
        at: Date.now(),
      };
      updateMessages(chatKey, (list) =>
        list.some((m) => m.id === tutorMsgId)
          ? list.map((m) => (m.id === tutorMsgId ? answer : m))
          : [...list, answer],
      );
    };

    try {
      let sessionId = activeChatId;
      if (!sessionId) {
        // A new chat, made under this student so it lists in their history. v1 answers
        // classes 8 to 12, within one subject.
        const profile: Profile = {
          grade: Math.max(8, Math.min(12, activeProfile.classNum)) as Profile['grade'],
          subject: 'science',
          display_name: activeProfile.name.slice(0, 40),
        };
        const created = await createSession(profile, profileId);
        if (profileIdRef.current !== profileId) return;
        const newId = created.session_id;
        sessionId = newId;
        const draft = chatKey;
        chatKey = newId;
        setMessages((prev) => {
          const { [draft]: moved = [], ...rest } = prev;
          return { ...rest, [newId]: moved };
        });
        setActiveChatId(newId);
        setSessions((prev) => [{ ...created, preview: text.slice(0, 120) }, ...prev]);
      }

      const stream = askQuestion(sessionId, { question: text, input_mode: inputMode }, controller.signal);
      for await (const event of stream) {
        if (profileIdRef.current !== profileId) break;
        if (event.type === 'turn.started') {
          speech?.beginTurn(event.data.turn_id);
        } else if (event.type === 'retrieval.completed') {
          if (event.data.sources && event.data.sources.length > 0 && event.data.sources[0]) {
            rawSources = event.data.sources;
            retrievedSource = formatSource(event.data.sources[0]);
            setThinking({
              steps: [
                { label: 'Looking in your textbook', state: 'done' },
                { label: 'Found it in ' + retrievedSource.label, state: 'current' },
              ],
            });
          } else {
            setThinking({
              steps: [{ label: 'Looking in your textbook', state: 'done' }],
            });
          }
        } else if (event.type === 'answer.delta') {
          setPhase('answering');
          setThinking(null);
          accumulatedText += event.data.text;
          await speech?.push(event.data.text);
          showAnswer();
        } else if (event.type === 'answer.completed') {
          accumulatedText = event.data.answer;
          showAnswer();
        } else if (event.type === 'error') {
          setError(event.data);
        }
      }
    } catch (err: unknown) {
      if (controller.signal.aborted) {
        // Aborted
      } else if (err instanceof ApiError && err.problem.code === 'SESSION_NOT_FOUND') {
        // The chat is gone (a chat of an earlier run, after a restart): drop it from the list.
        setSessions((prev) => prev.filter((s) => s.session_id !== chatKey));
        setError(err.problem);
      } else {
        const prob = toProblem(err);
        setError(prob);
      }
    } finally {
      // Speech is optional and drains independently after the response UI becomes idle.
      if (speech) {
        if (controller.signal.aborted) {
          speech.cancel();
          if (speechRef.current === speech) stopSpeaking();
        } else {
          void speech.finishResponse().catch(() => undefined);
        }
      }
      if (runningController.current === controller) runningController.current = null;
      setPhase('idle');
      setThinking(null);
      // The list's order and titles as the backend now has them.
      if (profileIdRef.current === profileId) void refreshSessions(profileId);
    }
  };

  const value: ChatStoreContextType = {
    chats,
    activeChatId,
    activeChat,
    phase,
    thinking,
    error,
    voiceSettings,
    speakingId,
    spokenWord,
    openChat,
    newChat,
    ask,
    stop,
    dismissError,
    setVoiceSettings,
    speak,
    stopSpeaking,
  };

  return React.createElement(ChatContext.Provider, { value }, children);
}

export function useChatStore(): ChatStoreContextType {
  const context = useContext(ChatContext);
  if (!context) {
    throw new Error('useChatStore must be used within a ChatProvider');
  }
  return context;
}
