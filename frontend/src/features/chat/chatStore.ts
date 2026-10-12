import React, { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { toProblem } from '../../api/http';
import type { Problem, Profile, Source } from '../../api/types';
import { useProfileStore } from '../profiles/profileStore';
import { createSession, loadSavedChats, saveChats, streamTurn } from './chatApi';
import type { ChatItem, ChatMessage, ChatPhase, ChatSource, ThinkingState, VoiceSettings } from './chatTypes';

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
  ask: (question: string) => Promise<void>;
  stop: () => void;
  dismissError: () => void;
  setVoiceSettings: (settings: Partial<VoiceSettings>) => void;
  speak: (message: ChatMessage) => void;
  stopSpeaking: () => void;
}

const ChatContext = createContext<ChatStoreContextType | null>(null);

export function ChatProvider({ children }: { children: ReactNode }) {
  const { activeProfile } = useProfileStore();
  const [allChats, setAllChats] = useState<ChatItem[]>(() => loadSavedChats());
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
  const sessionMap = useRef<Map<string, string>>(new Map()); // chatId -> backend sessionId

  // Filter chats by active profile
  const profileChats = allChats.filter((c) => c.profileId === activeProfile?.id);
  const activeChat = profileChats.find((c) => c.id === activeChatId) ?? null;

  useEffect(() => {
    saveChats(allChats);
  }, [allChats]);

  // Clean up if profile changes
  useEffect(() => {
    setActiveChatId(null);
    setPhase('idle');
    setThinking(null);
    setError(null);
    stopSpeaking();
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
  };

  const newChat = () => {
    openChat(null);
  };

  const dismissError = () => setError(null);

  const stopSpeaking = () => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    setSpeakingId(null);
    setSpokenWord(-1);
  };

  const speak = (message: ChatMessage) => {
    stopSpeaking();
    if (!voiceSettings.voiceOn || typeof window === 'undefined' || !('speechSynthesis' in window)) {
      return;
    }

    const utterance = new SpeechSynthesisUtterance(message.text);
    utterance.rate = voiceSettings.speed === 'slow' ? 0.85 : 1.0;
    utterance.lang = 'en-IN';

    utterance.onstart = () => {
      setSpeakingId(message.id);
      setSpokenWord(0);
    };

    utterance.onboundary = (event) => {
      if (event.name === 'word') {
        setSpokenWord(event.charIndex);
      }
    };

    utterance.onend = () => {
      setSpeakingId(null);
      setSpokenWord(-1);
    };

    utterance.onerror = () => {
      setSpeakingId(null);
      setSpokenWord(-1);
    };

    window.speechSynthesis.speak(utterance);
  };

  const stop = () => {
    if (runningController.current) {
      runningController.current.abort();
      runningController.current = null;
    }
    setPhase('idle');
    setThinking(null);
  };

  const ask = async (question: string) => {
    const text = question.trim();
    if (!text || !activeProfile || phase !== 'idle') return;

    stopSpeaking();
    setError(null);

    const controller = new AbortController();
    runningController.current = controller;

    let chatId = activeChatId;
    let currentChat = activeChat;

    const studentMsg: ChatMessage = {
      id: generateId(),
      role: 'student',
      text,
      at: Date.now(),
    };

    if (!chatId || !currentChat) {
      chatId = generateId();
      currentChat = {
        id: chatId,
        profileId: activeProfile.id,
        title: text.length > 32 ? text.substring(0, 32) + '...' : text,
        titled: false,
        messages: [studentMsg],
        createdAt: Date.now(),
        updatedAt: Date.now(),
      };
      setAllChats((prev) => [currentChat!, ...prev]);
      setActiveChatId(chatId);
    } else {
      currentChat = {
        ...currentChat,
        messages: [...currentChat.messages, studentMsg],
        updatedAt: Date.now(),
      };
      setAllChats((prev) => prev.map((c) => (c.id === chatId ? currentChat! : c)));
    }

    setPhase('thinking');
    setThinking({
      steps: [{ label: 'Looking in your textbook', state: 'current' }],
      slow: false,
    });

    const tutorMsgId = generateId();
    let accumulatedText = '';
    let retrievedSource: ChatSource | undefined;
    let rawSources: Source[] | undefined;

    try {
      let backendSessionId = sessionMap.current.get(chatId);
      if (!backendSessionId) {
        // Backend Grade serves classes 8 to 12
        const backendGrade = Math.max(8, Math.min(12, activeProfile.classNum)) as 8 | 9 | 10 | 11 | 12;
        const profilePayload: Profile = {
          grade: backendGrade,
          subject: 'science',
          display_name: activeProfile.name,
        };
        const createdSession = await createSession(profilePayload);
        backendSessionId = createdSession.session_id;
        sessionMap.current.set(chatId, backendSessionId);
      }

      for await (const event of streamTurn(
        backendSessionId,
        { question: text, input_mode: 'text' },
        controller.signal,
      )) {
        if (event.type === 'turn.started') {
          // turn started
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

          const currentAnswer: ChatMessage = {
            id: tutorMsgId,
            role: 'tutor',
            text: accumulatedText,
            source: retrievedSource,
            rawSources,
            at: Date.now(),
          };

          setAllChats((prev) =>
            prev.map((c) => {
              if (c.id !== chatId) return c;
              const hasTutorMsg = c.messages.some((m) => m.id === tutorMsgId);
              const msgs = hasTutorMsg
                ? c.messages.map((m) => (m.id === tutorMsgId ? currentAnswer : m))
                : [...c.messages, currentAnswer];
              return { ...c, messages: msgs, updatedAt: Date.now() };
            }),
          );
        } else if (event.type === 'answer.completed') {
          accumulatedText = event.data.answer;
          const finalAnswer: ChatMessage = {
            id: tutorMsgId,
            role: 'tutor',
            text: accumulatedText,
            source: retrievedSource,
            rawSources,
            at: Date.now(),
          };

          setAllChats((prev) =>
            prev.map((c) => {
              if (c.id !== chatId) return c;
              const hasTutorMsg = c.messages.some((m) => m.id === tutorMsgId);
              const msgs = hasTutorMsg
                ? c.messages.map((m) => (m.id === tutorMsgId ? finalAnswer : m))
                : [...c.messages, finalAnswer];
              return { ...c, messages: msgs, updatedAt: Date.now() };
            }),
          );

          if (voiceSettings.voiceOn) {
            speak(finalAnswer);
          }
        } else if (event.type === 'error') {
          setError(event.data);
        }
      }
    } catch (err: unknown) {
      if (controller.signal.aborted) {
        // Aborted
      } else {
        const prob = toProblem(err);
        setError(prob);
      }
    } finally {
      runningController.current = null;
      setPhase('idle');
      setThinking(null);
    }
  };

  const value: ChatStoreContextType = {
    chats: profileChats,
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
