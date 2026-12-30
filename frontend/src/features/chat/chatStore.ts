import React, { createContext, useContext, useEffect, useReducer, useRef, useState, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import { listPractice, listProfileSessions, listTurns } from '../../api/endpoints/sessions';
import { askQuestion, primeTutor } from '../../api/endpoints/turns';
import { ApiError, toProblem } from '../../api/http';
import type { PracticeHistory, Problem, Session, Source, SupportCard, Turn } from '../../api/types';
import { useProfileStore } from '../profiles/profileStore';
import { activeChatStorageKey, readStoredChatId, writeStoredChatId } from './activeChatStorage';
import { BrowserAudioPlayer, SpeechPipeline, type SpokenChunk } from './speechPipeline';
import { countAnswerWords, playbackSegmentIndex } from '../../shared/utils/answerText';
import { cancelSpeech, speakText } from '../../shared/utils/ttsHelper';
import type { ChatItem, ChatMessage, ChatPhase, ChatSource, ThinkingState, VoiceSettings } from './chatTypes';
import { speechNoticeReducer } from './speechNotice';
import { AnswerReveal } from './answerReveal';
import { useOnline } from './useOnline';

// Messages of the chat being started: it has no id until its first question makes it.
const NEW_CHAT = '';

const OFFLINE_WORD_REVEAL_INTERVAL_MS = 80;

export { activeChatStorageKey, readStoredChatId, writeStoredChatId };

// How long a withdrawn answer fades before its replacement takes its place (--t-fade).
const WITHDRAW_FADE_MS = 200;

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

function generateId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return 'msg_' + Math.random().toString(36).substring(2, 9) + Date.now().toString(36);
}

function cleanChapterNumber(chapter?: string | null): string {
  if (!chapter) return '';
  const trimmed = chapter.trim();
  // Strip redundant "Chapter" / "Ch." prefix (e.g. "Chapter 10" -> "10", "Chapter 8" -> "8")
  return trimmed.replace(/^(?:chapter|ch\.?)\s*/i, '').trim();
}

function formatSource(source: Source): ChatSource {
  const cleanChapter = cleanChapterNumber(source.chapter);
  const subject = source.subject
    ? source.subject.charAt(0).toUpperCase() + source.subject.slice(1).toLowerCase()
    : '';
  const chapterPart = cleanChapter ? `Ch ${cleanChapter} · ` : '';
  const pagePart = source.page_start ? `p. ${source.page_start}` : '';
  return {
    label: `NCERT · Class ${source.grade} ${subject} · ${chapterPart}${pagePart}`,
    detail: `${source.title}${cleanChapter ? `, Chapter ${cleanChapter}` : ''}${source.heading ? `: ${source.heading}` : ''} · ${pagePart}`,
  };
}

/** A turn from the history as the question and answer the conversation shows. */
export function turnMessages(turn: Turn): ChatMessage[] {
  const at = Date.parse(turn.created_at);
  const practiceTurnId = turn.practice_turn_id ?? undefined;
  const messages: ChatMessage[] = [
    {
      id: `${turn.turn_id}:question`,
      role: 'student',
      text: turn.question,
      ...(practiceTurnId ? { practiceTurnId } : {}),
      at,
    },
  ];
  if (turn.answer) {
    const [first] = turn.sources;
    // In place of the answer (the crisis list matched), or under it (the model sensed distress).
    const card = turn.guardrail === 'crisis_card' ? (turn.support_card ?? undefined) : undefined;
    const cardAfter = turn.guardrail === 'distress_card' ? (turn.support_card ?? undefined) : undefined;
    messages.push({
      id: turn.turn_id,
      turnId: turn.turn_id,
      ...(practiceTurnId ? { practiceTurnId } : {}),
      role: 'tutor',
      // A support card is read aloud from its own script, the numbers digit by digit.
      text: card ? card.spoken : turn.answer,
      supportCard: card,
      supportCardAfter: cardAfter,
      withdrawn: turn.guardrail === 'withdrawn' || turn.guardrail === 'refused' || undefined,
      // With a support card, no pages: what the search found is not what the reply is about,
      // and without pages no questions to ask next are fetched.
      // Nor a book line when the online model did not say which pages it used (#139).
      source: card || cardAfter || turn.pages_unnamed || !first ? undefined : formatSource(first),
      rawSources: card || cardAfter ? undefined : turn.sources,
      notFromBooks: (!card && !cardAfter && turn.not_from_books) || undefined,
      model: card ? undefined : turn.model,
      at: turn.completed_at ? Date.parse(turn.completed_at) : at,
    });
  }
  return messages;
}

function toChatItem(session: Session, messages: ChatMessage[] | undefined): ChatItem {
  const title = (session.title ?? '').replace(/\s+/g, ' ').trim();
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

const SESSION_START_UNCONFIRMED: Problem = {
  type: 'urn:ai-tutor:error:session-start-unconfirmed',
  title: 'Chat start could not be confirmed',
  status: 0,
  code: 'SESSION_START_UNCONFIRMED',
  detail: 'The request may have reached the tutor, but the new chat could not be confirmed.',
  hint: 'Check chat history before asking this question again.',
};

export interface AskOptions {
  // Answered from the pages of the question it follows, not searched again (the app's buttons).
  keepPages?: boolean;
  // The student's answer to a practice question: the tutor explains, with no verdict.
  practiceAnswer?: boolean;
  // Turn id of the answered PracticeCard so the backend uses that turn's pages and question.
  practiceTurnId?: string;
  // Turn id of the assistant answer when clicking "Make It Simpler".
  simplifyTurnId?: string;
}

export interface ChatStoreContextType {
  chats: ChatItem[];
  activeChatId: string | null;
  activeChat: ChatItem | null;
  isRestoringChat?: boolean;
  phase: ChatPhase;
  thinking: ThinkingState | null;
  error: Problem | null;
  speechNotice: string | null;
  retryAllowed: boolean;
  voiceSettings: VoiceSettings;
  speakingId: string | null;
  /** The answer the voice read to its end, until anything is read again; not one it was stopped on. */
  spokeToEnd: string | null;
  spokenWord: number;
  online: ReturnType<typeof useOnline>;
  openChat: (id: string | null) => void;
  newChat: () => void;
  ask: (question: string, inputMode?: 'text' | 'voice', options?: AskOptions) => Promise<void>;
  stop: () => void;
  dismissError: () => void;
  setVoiceSettings: (settings: Partial<VoiceSettings>) => void;
  speak: (message: ChatMessage) => void;
  stopSpeaking: () => void;
  setPracticeAttempt?: (
    turnId: string,
    attempt: { attemptId: string; selfCheck: 'got_it' | 'missed' | null },
  ) => void;
}

const ChatContext = createContext<ChatStoreContextType | null>(null);

type PracticeAttemptItem = PracticeHistory['attempts'][number];

/** Loads every saved practice attempt for a profile, newest first, across all pages. */
export async function loadAllPractice(profileId: string): Promise<PracticeAttemptItem[]> {
  const all: PracticeAttemptItem[] = [];
  let offset = 0;
  let hasMore = true;
  while (hasMore) {
    try {
      const page = await listPractice(profileId, 100, offset);
      all.push(...page.attempts);
      hasMore = page.has_more && page.attempts.length > 0;
      offset += page.attempts.length;
    } catch {
      break;
    }
  }
  return all;
}

/** Loads a chat's turns and attaches all saved practice attempts for that session. */
export async function hydrateChatHistory(profileId: string, sessionId: string): Promise<ChatMessage[]> {
  const practicePromise = loadAllPractice(profileId);
  const turns: Turn[] = [];
  let offset = 0;
  let hasMore = true;
  while (hasMore) {
    const page = await listTurns(profileId, sessionId, 100, offset);
    turns.push(...page.turns);
    hasMore = page.has_more && page.turns.length > 0;
    offset += page.turns.length;
  }
  const practiceAttempts = await practicePromise;
  const attempts = new Map<string, { attemptId: string; reply?: string; selfCheck: 'got_it' | 'missed' | null }>();
  for (const a of practiceAttempts) {
    if (a.session_id === sessionId && !attempts.has(a.turn_id)) {
      attempts.set(a.turn_id, { attemptId: a.attempt_id, reply: a.reply, selfCheck: a.self_check ?? null });
    }
  }
  return turns.flatMap(turnMessages).map((msg) =>
    msg.role === 'tutor' && msg.turnId && attempts.has(msg.turnId)
      ? { ...msg, practiceAttempt: attempts.get(msg.turnId) }
      : msg,
  );
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const { activeProfile } = useProfileStore();
  // The profile's chats, most recently active first, as the API lists them.
  const [sessions, setSessions] = useState<Session[]>([]);
  // Each chat's conversation, loaded from its history when it is first opened.
  const [messages, setMessages] = useState<Record<string, ChatMessage[]>>({});
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [isRestoringChat, setIsRestoringChat] = useState(false);
  const [phase, setPhase] = useState<ChatPhase>('idle');
  const [thinking, setThinking] = useState<ThinkingState | null>(null);
  const [error, setError] = useState<Problem | null>(null);
  const [speechNotice, dispatchSpeechNotice] = useReducer(speechNoticeReducer, null);
  const [retryAllowed, setRetryAllowed] = useState(true);
  const [voiceSettings, setVoiceSettingsState] = useState<VoiceSettings>({
    voiceOn: true,
    speed: 'normal',
  });
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const [spokenWord, setSpokenWord] = useState<number>(-1);
  const [spokeToEnd, setSpokeToEnd] = useState<string | null>(null);
  // Counts stops, so a Web Speech fallback that ends because it was cancelled doesn't count as read to its end.
  const stopsRef = useRef(0);
  const online = useOnline(phase);

  const runningController = useRef<AbortController | null>(null);
  const submittingRef = useRef(false);
  const requestGenerationRef = useRef(0);
  const selectionVersionRef = useRef(0);
  const speechRef = useRef<SpeechPipeline | null>(null);
  const revealRef = useRef<AnswerReveal | null>(null);
  // Chats in which the student has been told not to share personal details: once a chat.
  const notedChatsRef = useRef<Set<string>>(new Set());
  const tickerRef = useRef<number | null>(null);
  // Answers from a profile that is no longer active are dropped.
  const profileIdRef = useRef<string | null>(null);
  profileIdRef.current = activeProfile?.id ?? null;

  useEffect(() => {
    revealRef.current?.setIntervalMs(online.state?.online ? 0 : OFFLINE_WORD_REVEAL_INTERVAL_MS);
  }, [online.state?.online]);

  // A chat whose first question never got an answer started has nothing to show.
  const chats = sessions
    .filter((session) => session.turn_count > 0 || session.session_id === activeChatId)
    .map((session) => toChatItem(session, messages[session.session_id]));
  const activeChat = activeChatId
    ? (chats.find((c) => c.id === activeChatId) ??
      (messages[activeChatId]
        ? {
            id: activeChatId,
            profileId: activeProfile?.id ?? '',
            title: 'New chat',
            titled: false,
            messages: messages[activeChatId],
            createdAt: Date.now(),
            updatedAt: Date.now(),
          }
        : null))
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

  /** The profile's saved chats, most recently active first. */
  const refreshSessions = async (
    profileId: string,
    options: { restoreActiveChat?: boolean } = {},
  ) => {
    const selectionVersion = selectionVersionRef.current;
    try {
      const list: Session[] = [];
      let offset = 0;
      let hasMore = true;
      while (hasMore) {
        const page = await listProfileSessions(profileId, 100, offset);
        list.push(...page.sessions);
        hasMore = page.has_more;
        offset += page.sessions.length;
      }
      if (profileIdRef.current !== profileId) return;
      setSessions(list);

      if (options.restoreActiveChat && selectionVersionRef.current === selectionVersion) {
        const savedChatId = readStoredChatId(profileId);
        if (savedChatId) {
          const exists = list.some((s) => s.session_id === savedChatId);
          if (exists) {
            setActiveChatId(savedChatId);
            await loadHistory(profileId, savedChatId);
          } else {
            writeStoredChatId(profileId, null);
          }
        }
      }
    } catch (err) {
      if (profileIdRef.current !== profileId) return;
      // A previously selected profile may have been removed from the backend.
      if (err instanceof ApiError && err.problem.code === 'PROFILE_NOT_FOUND') setSessions([]);
      else setError(toProblem(err));
    } finally {
      if (options.restoreActiveChat && profileIdRef.current === profileId) {
        setIsRestoringChat(false);
      }
    }
  };

  /** Loads a chat's questions and answers from its history, oldest first. */
  const loadHistory = async (profileId: string, sessionId: string) => {
    try {
      const hydrated = await hydrateChatHistory(profileId, sessionId);
      if (profileIdRef.current !== profileId) return;
      setMessages((prev) => ({ ...prev, [sessionId]: hydrated }));
    } catch (err) {
      if (profileIdRef.current === profileId) setError(toProblem(err));
    }
  };

  // A different profile: its own chat list, and its saved active chat (if any).
  useEffect(() => {
    runningController.current?.abort();
    runningController.current = null;
    requestGenerationRef.current += 1;
    selectionVersionRef.current += 1;
    submittingRef.current = false;
    setSessions([]);
    setMessages({});
    setActiveChatId(null);
    setPhase('idle');
    setThinking(null);
    setError(null);
    dispatchSpeechNotice({ type: 'clear' });
    setRetryAllowed(true);
    stopSpeaking();
    if (activeProfile) {
      setIsRestoringChat(Boolean(readStoredChatId(activeProfile.id)));
      void refreshSessions(activeProfile.id, { restoreActiveChat: true });
    } else {
      setIsRestoringChat(false);
    }
  }, [activeProfile?.id]);

  // The model reads the start every prompt shares once, for this student's class, so the first
  // answer starts as quickly as the next ones. Only a speed-up: failures are ignored.
  useEffect(() => {
    if (activeProfile) primeTutor(activeProfile.id).catch(() => {});
  }, [activeProfile?.id, activeProfile?.classNum]);

  const setVoiceSettings = (update: Partial<VoiceSettings>) => {
    setVoiceSettingsState((prev) => ({ ...prev, ...update }));
    if (update.voiceOn === false) {
      stopSpeaking();
    }
  };

  const openChat = (id: string | null) => {
    selectionVersionRef.current += 1;
    setIsRestoringChat(false);
    stopSpeaking();
    runningController.current?.abort();
    runningController.current = null;
    requestGenerationRef.current += 1;
    submittingRef.current = false;
    setActiveChatId(id);
    setPhase('idle');
    setThinking(null);
    setError(null);
    dispatchSpeechNotice({ type: 'clear' });
    setRetryAllowed(true);
    if (id && activeProfile) {
      writeStoredChatId(activeProfile.id, id);
      if (messages[id] === undefined) void loadHistory(activeProfile.id, id);
    }
  };

  // Nothing is made yet: the first question makes the chat.
  const newChat = () => {
    if (activeProfile) writeStoredChatId(activeProfile.id, null);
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
    stopsRef.current += 1;
    cancelSpeech();
    stopTicker();
    setSpeakingId(null);
    setSpokeToEnd(null);
    setSpokenWord(-1);
  };

  useEffect(() => stopSpeaking, []);

  /** Offline Piper speech for one answer, as on dev (useTurn): text is split into sentences,
   * each synthesized by the backend and played in order while the answer is still streaming.
   * A new answer owns playback, so whatever is still playing stops. */
  const startSpeech = (messageId: string): SpeechPipeline => {
    stopSpeaking();
    dispatchSpeechNotice({ type: 'clear' });
    let nextWord = 0;
    const pipelinePlayer = new BrowserAudioPlayer();
    let pipeline: SpeechPipeline;
    pipeline = new SpeechPipeline({
      player: pipelinePlayer,
      responseId: messageId,
      isActiveResponse: () => speechRef.current === pipeline,
      speed: voiceSettings.speed === 'slow' ? 0.85 : 1.0,
      onMetric: (metric) => {
        if (!import.meta.env.DEV) return;
        console.info(
          JSON.stringify({
            event: metric.name,
            response_id: messageId,
            active_response_id: speechRef.current === pipeline ? messageId : null,
            turn_id: metric.turnId,
            chunk_id: metric.chunkId,
            timestamp_ms: metric.at,
            ...(metric.value === undefined ? {} : { queue_depth: metric.value }),
          }),
        );
      },
      onError: ({ stage, turnId, chunkId, error }) => {
        if (speechRef.current !== pipeline) return;
        console.error('[TTS] speech chunk failed', {
          stage,
          turnId,
          chunkId,
          errorType: error instanceof Error ? error.name : typeof error,
        });
        dispatchSpeechNotice({ type: 'failed' });
      },
      onChunkStart: (chunk: SpokenChunk) => {
        if (speechRef.current !== pipeline) return;
        // Clips play in order, so each one starts where the previous one's words ended.
        const words = countAnswerWords(chunk.text);
        const startWord = nextWord;
        nextWord += words;
        stopTicker();
        setSpeakingId(messageId);
        // SPICOR does not expose word timestamps, so this distributes visible
        // words across each clip as a playback-position-based estimate only.
        const follow = () => {
          if (pipelinePlayer.isPlaying?.() === false) return;
          const position = pipelinePlayer.getPlaybackPositionMs?.() ?? 0;
          const highlighted = chunk.segments?.length
            ? playbackSegmentIndex(startWord, chunk.segments, chunk.durationMs, position)
            : startWord;
          setSpokenWord(highlighted);
        };
        follow();
        tickerRef.current = window.setInterval(follow, 80);
      },
      onPlaybackComplete: () => {
        if (speechRef.current !== pipeline) return;
        stopTicker();
        speechRef.current = null;
        setSpeakingId(null);
        setSpokeToEnd(messageId);
        setSpokenWord(-1);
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
    const rate = voiceSettings.speed === 'slow' ? 0.85 : 1.0;
    if (import.meta.env.DEV && import.meta.env.MODE !== 'test') {
      console.info('[TTS-DIAGNOSTIC] response_text_selected', {
        response_id: message.id,
        displayed_response_id: message.id,
        text: message.text,
      });
    }
    const pipeline = startSpeech(message.id);
    pipeline.beginTurn(message.id);
    void pipeline
      .push(message.text)
      .then(() => pipeline.finishResponse())
      .catch(() => {
        // Fallback to standardized Web Speech synthesis with Indian English voice
        if (import.meta.env.DEV && import.meta.env.MODE !== 'test') {
          console.warn('[TTS-DIAGNOSTIC] web_speech_fallback', {
            response_id: message.id,
            active_response_id: speechRef.current === pipeline ? message.id : null,
            text: message.text,
          });
        }
        pipeline.cancel();
        if (speechRef.current === pipeline) speechRef.current = null;
        let fallbackActive = true;
        const stops = stopsRef.current;
        void speakText(message.text, {
          rate,
          onStart: () => {
            if (fallbackActive) setSpeakingId(message.id);
          },
          onEnd: () => {
            if (!fallbackActive) return;
            fallbackActive = false;
            setSpeakingId(null);
            if (stopsRef.current === stops) setSpokeToEnd(message.id);
            setSpokenWord(-1);
          },
        });
      });
  };

  const stop = () => {
    if (runningController.current) {
      runningController.current.abort();
      runningController.current = null;
    }
    setPhase('idle');
    setThinking(null);
  };

  const ask = async (question: string, inputMode: 'text' | 'voice' = 'text', options: AskOptions = {}) => {
    const text = question.trim();
    if (!text || !activeProfile || phase !== 'idle' || submittingRef.current) return;
    const profileId = activeProfile.id;
    submittingRef.current = true;
    const requestGeneration = ++requestGenerationRef.current;

    stopSpeaking();
    setError(null);
    dispatchSpeechNotice({ type: 'clear' });

    const controller = new AbortController();
    runningController.current = controller;

    // Where this question's messages go. A new chat gets its id from turn.started.
    let chatKey = activeChatId ?? NEW_CHAT;
    let sessionId = activeChatId;
    let sawTurnStarted = false;
    const practiceAnswer = Boolean(options.practiceAnswer && sessionId);
    const practiceTurnId = practiceAnswer ? options.practiceTurnId : undefined;
    const simplifyTurnId = !practiceAnswer && sessionId ? options.simplifyTurnId : undefined;
    const studentMsg: ChatMessage = {
      id: generateId(),
      role: 'student',
      text,
      ...(practiceTurnId ? { practiceTurnId } : {}),
      at: Date.now(),
    };
    updateMessages(chatKey, (list) => [...list, studentMsg]);

    const isSimpler = text.toLowerCase().includes('simpler') || Boolean(options.keepPages);
    setPhase('thinking');
    const setStep = (step: Parameters<typeof setThinking>[0]) => {
      if (!practiceTurnId) setThinking(step);
    };
    setStep({
      steps: [
        {
          label: options.practiceAnswer
            ? 'Looking at your answer'
            : isSimpler
              ? text.toLowerCase().includes('simpler')
                ? 'Putting it into simpler words'
                : 'Working on it from the same pages'
              : `Searching your Class ${activeProfile.classNum} books`,
          state: 'current',
          kind: isSimpler ? 'write' : 'search',
        },
      ],
      slow: false,
    });
    const slowTimer = setTimeout(() => {
      setThinking((prev) => (prev ? { ...prev, slow: true } : null));
    }, 10_000);

    const tutorMsgId = generateId();
    // Speech starts with the first sentence, while the rest of the answer is still streaming.
    let speech = voiceSettings.voiceOn ? startSpeech(tutorMsgId) : null;
    let displayedText = '';
    let previewMode = false;
    let preview = '';
    let previewVerified = 0;
    let previewPending = false;
    let matchingDeltas = '';
    let retrievedSource: ChatSource | undefined;
    let rawSources: Source[] | undefined;
    let notFromBooks = false;
    let answeredBy: string | undefined;
    // The guardrails (docs/architecture/Guardrails for Online Answers.md, 5).
    let turnId: string | undefined;
    let supportCard: SupportCard | undefined;
    let supportCardAfter: SupportCard | undefined;
    // The card's script, read once the reply's words are: the card comes before them.
    let cardSpeech: string | undefined;
    let withdrawn = false;
    let fading = false;
    let note: string | undefined;

    const showAnswer = () => {
      const answer: ChatMessage = {
        id: tutorMsgId,
        turnId,
        ...(practiceTurnId ? { practiceTurnId } : {}),
        role: 'tutor',
        text: previewPending ? displayedText.slice(0, previewVerified) : displayedText,
        provisional: previewPending ? displayedText.slice(previewVerified) || undefined : undefined,
        previewMode: previewMode || undefined,
        // The card under an answer arrives after the sources: from then on they are hidden.
        source: supportCard || supportCardAfter ? undefined : retrievedSource,
        rawSources: supportCard || supportCardAfter ? undefined : rawSources,
        notFromBooks: (!supportCard && !supportCardAfter && notFromBooks) || undefined,
        model: supportCard ? undefined : answeredBy,
        supportCard,
        supportCardAfter,
        withdrawn: withdrawn || undefined,
        fading: fading || undefined,
        note,
        live: true,
        at: Date.now(),
      };
      updateMessages(chatKey, (list) =>
        list.some((m) => m.id === tutorMsgId)
          ? list.map((m) => (m.id === tutorMsgId ? answer : m))
          : [...list, answer],
      );
    };

    const reveal = new AnswerReveal((text) => {
      displayedText += text;
      // Commit before the next frame so React cannot batch the whole burst into one paint.
      flushSync(showAnswer);
    }, controller.signal, online.state?.online ? 0 : OFFLINE_WORD_REVEAL_INTERVAL_MS);
    revealRef.current = reveal;
    const clearProvisional = () => {
      if (!previewPending) return;
      reveal.clear();
      displayedText = displayedText.slice(0, previewVerified);
      previewPending = false;
      preview = '';
      matchingDeltas = '';
      if (
        profileIdRef.current === profileId &&
        requestGenerationRef.current === requestGeneration
      ) showAnswer();
    };
    controller.signal.addEventListener('abort', clearProvisional);

    try {
      const stream = askQuestion(
        profileId,
        sessionId,
        {
          question: text,
          input_mode: inputMode,
          keep_pages: Boolean(options.keepPages && sessionId),
          practice_answer: practiceAnswer,
          ...(practiceTurnId ? { practice_turn_id: practiceTurnId } : {}),
          ...(simplifyTurnId ? { simplify_turn_id: simplifyTurnId } : {}),
          // null: a new chat searches every subject's books for the student's class.
          ...(sessionId ? {} : { subject: null }),
        },
        controller.signal,
      );
      for await (const event of stream) {
        if (
          controller.signal.aborted ||
          profileIdRef.current !== profileId ||
          requestGenerationRef.current !== requestGeneration
        ) {
          break;
        }
        if (event.type === 'turn.started') {
          if (
            event.data.profile_id !== profileId ||
            (sessionId && event.data.session_id !== sessionId) ||
            (sessionId ? event.data.new_session : !event.data.new_session)
          ) {
            throw new Error('The tutor returned a session that does not match this chat.');
          }
          sawTurnStarted = true;
          turnId = event.data.turn_id;
          if (!sessionId) {
            const newSessionId = event.data.session_id;
            sessionId = newSessionId;
            const draft = chatKey;
            chatKey = newSessionId;
            selectionVersionRef.current += 1;
            setMessages((prev) => {
              const { [draft]: moved = [], ...rest } = prev;
              return { ...rest, [newSessionId]: moved };
            });
            setActiveChatId(newSessionId);
            writeStoredChatId(profileId, newSessionId);
            setRetryAllowed(true);
          }
          speech?.beginTurn(event.data.turn_id);
        } else if (event.type === 'support.card' && event.data.after_answer) {
          // With the reply, which stays: the model sensed distress. It comes before the reply's
          // words and is shown above them; the voice reads it after them, so the words it
          // highlights are the reply's.
          supportCardAfter = event.data.card;
          cardSpeech = ` ${event.data.card.spoken}`;
          setPhase('answering');
          setThinking(null);
          showAnswer();
        } else if (event.type === 'support.card') {
          // In place of an answer: no model wrote it, and it is read aloud from its script.
          supportCard = event.data.card;
          displayedText = event.data.card.spoken;
          setPhase('answering');
          setThinking(null);
          showAnswer();
          await speech?.push(event.data.card.spoken);
        } else if (event.type === 'personal_details.noted') {
          if (!notedChatsRef.current.has(chatKey)) {
            notedChatsRef.current.add(chatKey);
            note = event.data.note;
          }
        } else if (event.type === 'answer.withdrawn') {
          // Take back everything shown and stop speaking at once; then the replacement takes
          // the answer's place, read aloud when the voice is on.
          clearProvisional();
          reveal.clear();
          if (speech) {
            speech.cancel();
            if (speechRef.current === speech) stopSpeaking();
            speech = null;
          }
          setThinking(null);
          if (displayedText && !prefersReducedMotion()) {
            fading = true;
            showAnswer();
            await new Promise((resolve) => setTimeout(resolve, WITHDRAW_FADE_MS));
          }
          if (
            profileIdRef.current !== profileId ||
            requestGenerationRef.current !== requestGeneration
          ) break;
          fading = false;
          withdrawn = true;
          displayedText = event.data.replacement;
          setPhase('answering');
          showAnswer();
          if (voiceSettings.voiceOn && !controller.signal.aborted) {
            speech = startSpeech(tutorMsgId);
            speech.beginTurn(turnId ?? tutorMsgId);
            await speech.push(event.data.replacement);
          }
        } else if (event.type === 'retrieval.completed') {
          if (event.data.sources && event.data.sources.length > 0 && event.data.sources[0]) {
            rawSources = event.data.sources;
            const first = event.data.sources[0];
            retrievedSource = formatSource(first);
            const cleanChapter = cleanChapterNumber(first.chapter);
            const subject = first.subject
              ? first.subject.charAt(0).toUpperCase() + first.subject.slice(1).toLowerCase()
              : '';
            const chapterPart = cleanChapter ? `, Chapter ${cleanChapter}` : '';
            const pagePart = first.page_start ? `, page ${first.page_start}` : '';
            const foundText = `Found it in ${subject}${chapterPart}${pagePart}`;
            setStep((prev) => ({
              steps: [
                {
                  label: foundText,
                  state: 'done',
                  kind: 'search',
                },
                {
                  label: 'Putting it into simple words',
                  state: 'current',
                  kind: 'write',
                },
              ],
              slow: prev?.slow ?? false,
            }));
          } else {
            setStep((prev) => ({
              steps: [
                {
                  label: `Searching your Class ${activeProfile.classNum} books`,
                  state: 'done',
                  kind: 'search',
                },
                {
                  label: 'Putting it into simple words',
                  state: 'current',
                  kind: 'write',
                },
              ],
              slow: prev?.slow ?? false,
            }));
          }
        } else if (event.type === 'answer.provisional') {
          previewMode = true;
          if (previewPending && !event.data.text.startsWith(preview)) {
            console.warn('Provisional answer did not extend the previous preview.');
            clearProvisional();
          }
          const added = event.data.text.slice(preview.length);
          preview = event.data.text;
          if (!previewPending) previewVerified = 0;
          previewPending = true;
          setPhase('answering');
          setThinking(null);
          for (const word of added.match(/\S+\s*|\s+/g) ?? []) reveal.push(word, true);
        } else if (event.type === 'answer.retract') {
          clearProvisional();
        } else if (event.type === 'answer.delta') {
          setPhase('answering');
          setThinking(null);
          if (withdrawn) continue; // never after answer.withdrawn; ignored if it ever is
          if (previewPending) {
            matchingDeltas += event.data.text;
            const comparable = matchingDeltas.trimStart();
            if (preview.startsWith(comparable)) {
              previewVerified = comparable.length;
              showAnswer();
            } else if (comparable.startsWith(preview)) {
              previewVerified = preview.length;
            } else {
              console.warn('Verified answer did not match the provisional preview.');
              const verified = matchingDeltas.trimStart();
              let common = 0;
              while (common < preview.length && preview[common] === verified[common]) common++;
              previewVerified = common;
              const shown = displayedText.slice(0, common);
              clearProvisional();
              for (const word of verified.slice(shown.length).match(/\s*\S+|\s+/g) ?? []) {
                reveal.push(word);
              }
            }
            if (previewPending && comparable.length >= preview.length) {
              const remainder = comparable.slice(preview.length);
              previewPending = false;
              reveal.verifyProvisional();
              showAnswer();
              for (const word of remainder.match(/\s*\S+|\s+/g) ?? []) reveal.push(word);
              matchingDeltas = '';
            }
          } else {
            reveal.push(event.data.text);
          }
          await speech?.push(event.data.text);
        } else if (event.type === 'answer.completed') {
          await reveal.finish();
          if (controller.signal.aborted) break;
          // A support card keeps its spoken script as the text; the card itself is shown.
          if (!supportCard) displayedText = event.data.answer;
          answeredBy = event.data.model;
          // The pages the answer cites, when the online model named the ones it used: they
          // replace those found before it, and may be none (it was not taught from the books).
          const cited = event.data.sources;
          if (cited) {
            rawSources = cited.length ? cited : undefined;
            retrievedSource = cited[0] ? formatSource(cited[0]) : undefined;
          }
          // It did not say which it used: no book line, but the pages stay for the buttons.
          if (event.data.pages_unnamed) retrievedSource = undefined;
          // It was sent pages and used none: said under the answer, in place of the book line.
          notFromBooks = event.data.not_from_books === true;
          showAnswer();
          if (event.data.finish_reason === 'length') {
            setError({
              type: 'urn:ai-tutor:error:answer-length-limit',
              title: 'Answer reached its generation limit',
              status: 200,
              code: 'ANSWER_LENGTH_LIMIT',
              detail: 'The tutor reached its output-token limit. The partial answer is preserved; ask for the remaining section to continue.',
            });
          }
        } else if (event.type === 'error') {
          clearProvisional();
          setError(event.data);
        }
      }
      if (!sawTurnStarted) {
        throw new Error('The answer stream ended before the chat session was confirmed.');
      }
    } catch (err: unknown) {
      clearProvisional();
      const requestIsCurrent =
        profileIdRef.current === profileId &&
        requestGenerationRef.current === requestGeneration;
      if (!requestIsCurrent) {
        // A different chat or profile now owns the screen.
      } else if (
        !sessionId &&
        !(err instanceof ApiError && err.problem.status > 0)
      ) {
        setRetryAllowed(false);
        setError(SESSION_START_UNCONFIRMED);
      } else if (controller.signal.aborted) {
        // The request was cancelled before an initial session was created.
      } else if (err instanceof ApiError && err.problem.code === 'SESSION_NOT_FOUND') {
        // The chat is gone (a chat of an earlier run, after a restart): drop it from the list.
        setSessions((prev) => prev.filter((s) => s.session_id !== chatKey));
        if (readStoredChatId(profileId) === chatKey) writeStoredChatId(profileId, null);
        setError(err.problem);
      } else {
        const prob = toProblem(err);
        setError(prob);
      }
    } finally {
      clearTimeout(slowTimer);
      controller.signal.removeEventListener('abort', clearProvisional);
      clearProvisional();
      await reveal.finish();
      reveal.dispose();
      if (revealRef.current === reveal) revealRef.current = null;
      // Speech is optional and drains independently after the response UI becomes idle.
      if (speech) {
        if (controller.signal.aborted) {
          speech.cancel();
          if (speechRef.current === speech) stopSpeaking();
        } else {
          const finishing = speech;
          void (cardSpeech ? finishing.push(cardSpeech) : Promise.resolve())
            .then(() => finishing.finishResponse())
            .catch(() => undefined);
        }
      }
      if (runningController.current === controller) runningController.current = null;
      if (requestGenerationRef.current === requestGeneration) {
        submittingRef.current = false;
        setPhase('idle');
        setThinking(null);
      }
      // The list's order and titles as the backend now has them.
      if (profileIdRef.current === profileId) void refreshSessions(profileId);
    }
  };

  const setPracticeAttempt = (
    turnId: string,
    attempt: { attemptId: string; selfCheck: 'got_it' | 'missed' | null },
  ) => {
    if (!activeChatId) return;
    updateMessages(activeChatId, (list) =>
      list.map((m) => (m.role === 'tutor' && m.turnId === turnId ? { ...m, practiceAttempt: attempt } : m)),
    );
  };

  const value: ChatStoreContextType = {
    chats,
    activeChatId,
    activeChat,
    isRestoringChat,
    phase,
    thinking,
    error,
    speechNotice,
    retryAllowed,
    voiceSettings,
    speakingId,
    spokeToEnd,
    spokenWord,
    online,
    openChat,
    newChat,
    ask,
    stop,
    dismissError,
    setVoiceSettings,
    speak,
    stopSpeaking,
    setPracticeAttempt,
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
