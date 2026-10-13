import React, { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError, toProblem } from '../../api/http';
import type { Problem, Profile, Source } from '../../api/types';
import { useProfileStore } from '../profiles/profileStore';
import {
  createSession,
  listBackendSessions,
  loadSavedChats,
  saveChats,
  splitSpeechChunks,
  streamTurn,
  synthesizeSpeech,
} from './chatApi';
import type { ChatItem, ChatMessage, ChatPhase, ChatSource, ThinkingState, VoiceSettings } from './chatTypes';
import { charIndexToWordIndex, extractSpokenWords } from '../../shared/utils/answerText';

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
  const pendingSessionId = useRef<string | null>(null);
  const currentAudioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlsRef = useRef<string[]>([]);
  const speechAbortRef = useRef<AbortController | null>(null);

  // Filter chats by active profile
  const profileChats = allChats.filter((c) => c.profileId === activeProfile?.id);
  const activeChat = profileChats.find((c) => c.id === activeChatId) ?? null;

  useEffect(() => {
    saveChats(allChats);
  }, [allChats]);

  // Clean up and initialize backend session when active profile changes
  useEffect(() => {
    setActiveChatId(null);
    setPhase('idle');
    setThinking(null);
    setError(null);
    stopSpeaking();

    if (activeProfile) {
      // Pre-warm backend session and inspect recent sessions
      const backendGrade = Math.max(8, Math.min(12, activeProfile.classNum)) as 8 | 9 | 10 | 11 | 12;
      void listBackendSessions().catch(() => ({ sessions: [] }));
      void createSession({
        grade: backendGrade,
        subject: 'science',
        display_name: activeProfile.name,
      })
        .then((session) => {
          pendingSessionId.current = session.session_id;
        })
        .catch((err) => {
          console.warn('Backend session pre-warming failed:', err);
        });
    }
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
    if (activeProfile) {
      const backendGrade = Math.max(8, Math.min(12, activeProfile.classNum)) as 8 | 9 | 10 | 11 | 12;
      void createSession({
        grade: backendGrade,
        subject: 'science',
        display_name: activeProfile.name,
      })
        .then((session) => {
          pendingSessionId.current = session.session_id;
        })
        .catch((err) => {
          console.warn('Backend session creation for new chat failed:', err);
        });
    }
  };

  const dismissError = () => setError(null);

  const tickerRef = useRef<number | null>(null);

  const stopSpeaking = () => {
    if (speechAbortRef.current) {
      speechAbortRef.current.abort();
      speechAbortRef.current = null;
    }
    if (tickerRef.current !== null) {
      clearInterval(tickerRef.current);
      tickerRef.current = null;
    }
    if (currentAudioRef.current) {
      currentAudioRef.current.pause();
      currentAudioRef.current.src = '';
      currentAudioRef.current = null;
    }
    for (const url of audioUrlsRef.current) {
      URL.revokeObjectURL(url);
    }
    audioUrlsRef.current = [];

    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    setSpeakingId(null);
    setSpokenWord(-1);
  };

  const speak = async (message: ChatMessage) => {
    stopSpeaking();
    if (!voiceSettings.voiceOn || typeof window === 'undefined') {
      return;
    }

    const { speechText, wordStarts, totalWords } = extractSpokenWords(message.text);
    if (!speechText.trim() || totalWords === 0) {
      return;
    }

    const abortController = new AbortController();
    speechAbortRef.current = abortController;
    const speed = voiceSettings.speed === 'slow' ? 0.85 : 1.0;

    setSpeakingId(message.id);
    setSpokenWord(0);

    const fallbackToSpeechSynthesis = () => {
      if (!('speechSynthesis' in window)) {
        stopSpeaking();
        return;
      }
      const utterance = new SpeechSynthesisUtterance(speechText);
      utterance.rate = speed;
      utterance.lang = 'en-IN';

      let hasBoundaryEvents = false;
      let startTime = 0;
      const msPerWord = voiceSettings.speed === 'slow' ? 570 : 440;

      utterance.onstart = () => {
        setSpeakingId(message.id);
        setSpokenWord(0);
        startTime = performance.now();

        tickerRef.current = window.setInterval(() => {
          if (!hasBoundaryEvents && startTime > 0) {
            const elapsed = performance.now() - startTime;
            const estimatedWord = Math.min(totalWords - 1, Math.floor(elapsed / msPerWord));
            setSpokenWord(estimatedWord);
          }
        }, 80);
      };

      utterance.onboundary = (event) => {
        if (event.name === 'word') {
          hasBoundaryEvents = true;
          const wordIndex = charIndexToWordIndex(event.charIndex, wordStarts);
          setSpokenWord(wordIndex);
        }
      };

      utterance.onend = () => stopSpeaking();
      utterance.onerror = () => stopSpeaking();

      window.speechSynthesis.speak(utterance);
    };

    try {
      // 1. Attempt backend TTS endpoint (/api/v1/speech/tts)
      const chunks = splitSpeechChunks(speechText, 500);
      if (chunks.length === 0) {
        stopSpeaking();
        return;
      }

      const audioBlobs: Blob[] = [];
      for (let i = 0; i < chunks.length; i++) {
        if (abortController.signal.aborted) return;
        const chunk = chunks[i];
        if (!chunk) continue;
        const blob = await synthesizeSpeech(chunk, speed, message.id, i + 1);
        audioBlobs.push(blob);
      }

      if (abortController.signal.aborted) return;

      // Play audio chunks sequentially
      let currentChunkIndex = 0;
      let wordsCoveredBeforeChunk = 0;

      const playNextChunk = () => {
        if (abortController.signal.aborted || currentChunkIndex >= audioBlobs.length) {
          stopSpeaking();
          return;
        }

        const blob = audioBlobs[currentChunkIndex];
        const chunkText = chunks[currentChunkIndex];
        if (!blob || !chunkText) {
          stopSpeaking();
          return;
        }

        const chunkWordCount = extractSpokenWords(chunkText).totalWords || 1;
        const chunkStartWord = wordsCoveredBeforeChunk;

        const url = URL.createObjectURL(blob);
        audioUrlsRef.current.push(url);
        const audio = new Audio(url);
        currentAudioRef.current = audio;

        audio.playbackRate = 1.0;

        audio.ontimeupdate = () => {
          if (abortController.signal.aborted) return;
          const duration = audio.duration || 1;
          const progress = Math.min(1, Math.max(0, audio.currentTime / duration));
          const chunkWord = Math.min(chunkWordCount - 1, Math.floor(progress * chunkWordCount));
          const globalWord = Math.min(totalWords - 1, chunkStartWord + chunkWord);
          setSpokenWord(globalWord);
        };

        audio.onended = () => {
          wordsCoveredBeforeChunk += chunkWordCount;
          currentChunkIndex++;
          playNextChunk();
        };

        audio.onerror = () => {
          wordsCoveredBeforeChunk += chunkWordCount;
          currentChunkIndex++;
          playNextChunk();
        };

        void audio.play().catch((err) => {
          console.warn('HTMLAudio play failed, falling back to speech synthesis', err);
          fallbackToSpeechSynthesis();
        });
      };

      playNextChunk();
    } catch (err) {
      console.warn('Backend TTS failed, using browser speech synthesis fallback:', err);
      if (!abortController.signal.aborted) {
        fallbackToSpeechSynthesis();
      }
    }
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
      let backendSessionId = sessionMap.current.get(chatId) ?? pendingSessionId.current;
      pendingSessionId.current = null;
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
      } else {
        sessionMap.current.set(chatId, backendSessionId);
      }

      for await (const event of streamTurn(
        backendSessionId,
        { question: text, input_mode: inputMode },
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
      } else if (err instanceof ApiError && err.problem.code === 'SESSION_NOT_FOUND') {
        sessionMap.current.delete(chatId);
        setError(err.problem);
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
