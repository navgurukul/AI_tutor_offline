import { PanelLeftOpen } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import {
  answerPractice,
  learnFromTurn,
  nextQuestions,
  practiceHint,
  selfCheckPractice,
} from '../../../api/endpoints/sessions';
import type { LearnedItem } from '../../../api/types';
import Drawer from '../../../shared/components/Drawer';
import IconButton from '../../../shared/components/IconButton';
import { animalOf } from '../../../shared/utils/animals';
import GetToKnowYou from '../../practice/GetToKnowYou';
import LearnedLine from '../../practice/LearnedLine';
import AskNext from '../../practice/AskNext';
import LearnActions, { type Ask } from '../../practice/LearnActions';
import MyPractice from '../../practice/MyPractice';
import PracticeCard from '../../practice/PracticeCard';
import { splitPractice } from '../../practice/practiceText';
import WelcomeBack from '../../practice/WelcomeBack';
import { WELCOME_BACK_AFTER_MS, placeIn } from '../../practice/learnText';
import { useProfileStore } from '../../profiles/profileStore';
import { opensAboutMe } from '../../privacy/switchChoice';
import ChatSidebar from '../components/ChatSidebar';
import { asksForPreferences } from '../components/PreferencesNudge';
import MessageComposer from '../components/MessageComposer';
import NowReading from '../components/NowReading';
import MessageList from '../components/MessageList';
import OnlineStatus from '../components/OnlineStatus';
import VoiceControl from '../components/VoiceControl';
import { useChatStore, writeStoredChatId } from '../chatStore';
import styles from './ChatPage.module.css';

export default function ChatPage() {
  const { activeProfile, isLoading, setActiveProfile, saveAbout, updateActive, applyProfile } =
    useProfileStore();
  const {
    chats,
    activeChatId,
    activeChat,
    isRestoringChat = false,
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
    speak,
    stopSpeaking,
    setVoiceSettings,
    setPracticeAttempt,
  } = useChatStore();
  const navigate = useNavigate();
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  // The sentence being read while the student has scrolled away from it, and their taps to go back.
  const [readingAway, setReadingAway] = useState<string | null>(null);
  const [jumpToReading, setJumpToReading] = useState(0);
  const [windowWidth, setWindowWidth] = useState(
    typeof window !== 'undefined' ? window.innerWidth : 1200,
  );

  useEffect(() => {
    const handleResize = () => setWindowWidth(window.innerWidth);
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  // About me, opened from the sidebar to change the answers and what the tutor remembers, or
  // straight away after switching to "I'm in" on the Privacy page with nothing told yet (#34).
  const [editingAbout, setEditingAbout] = useState(() => opensAboutMe(location.state));

  // Opened that way, it answers the nudge as the sidebar link does, and the route state is
  // cleared so going back or reloading does not open it again.
  useEffect(() => {
    if (!opensAboutMe(location.state)) return;
    if (activeProfile && !activeProfile.onboarded && asksForPreferences(activeProfile)) {
      void updateActive({ onboarded: true }).catch(() => {});
    }
    navigate(location.pathname, { replace: true, state: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state]);
  // What the online tutor learned from each answer's question, by answer, with an undo.
  const [learned, setLearned] = useState<Record<string, LearnedItem[]>>({});
  const learnAsked = useRef(new Set<string>());
  // What the student could ask next, by answer: online only, asked for once per answer.
  const [next, setNext] = useState<Record<string, string[]>>({});
  const nextAsked = useRef(new Set<string>());

  const messages = activeChat?.messages ?? [];
  const shown = messages.filter((message) => !message.practiceTurnId);
  const lastMessage = shown.at(-1);
  const lastAnswer = lastMessage?.role === 'tutor' ? lastMessage : undefined;
  // An answer from no textbook page ("not in your books") has nothing to build on.
  const fromBooks = Boolean(lastAnswer?.rawSources?.length);
  // Your turn: the practice question the latest answer ends with, once it is complete.
  // Never under a support card: the backend leaves the question out, and older turns may have one.
  const practice =
    phase === 'idle' && lastAnswer?.turnId && activeChatId &&
    !lastAnswer.supportCard && !lastAnswer.supportCardAfter
      ? splitPractice(lastAnswer.text).question
      : null;
  // My practice, opened from the sidebar or after a practice answer.
  const [showPractice, setShowPractice] = useState(false);
  // Open Your turn cards waiting for an answer (the latest, or an earlier one opened again): while
  // any waits, the dock steps back so the card leads.
  const [waitingCards, setWaitingCards] = useState<ReadonlySet<string>>(() => new Set());
  const practiceWaiting = waitingCards.size > 0;
  const setCardWaiting = useCallback((id: string, waiting: boolean) => {
    setWaitingCards((prev) => {
      if (prev.has(id) === waiting) return prev;
      const next = new Set(prev);
      if (waiting) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);
  // Starting the dock's mic, sending a new question, or answering another card folds open cards.
  const [practiceCollapse, setPracticeCollapse] = useState<{ seq: number; exceptId?: string }>({ seq: 0 });
  const foldWaitingCards = (exceptId?: string) => {
    if (practiceWaiting) setPracticeCollapse((prev) => ({ seq: prev.seq + 1, exceptId }));
  };
  const askNewQuestion = (...args: Parameters<typeof ask>) => {
    foldWaitingCards();
    void ask(...args);
  };
  const answerCount = shown.filter((message) => message.role === 'tutor').length;

  // The answer key is made as the question appears, so the student's answer is marked at once.
  useEffect(() => {
    if (!activeProfile || !activeChatId || !practice || !lastAnswer?.turnId) return;
    answerPractice(activeProfile.id, activeChatId, lastAnswer.turnId, practice).catch(() => {});
  }, [activeProfile?.id, activeChatId, lastAnswer?.turnId, practice]);

  // As an online answer ends, the tutor reads the student's question for what to remember
  // ("I love football"), and the profile has it for the next questions. Offline it is not
  // asked: the laptop's model is never used for it.
  useEffect(() => {
    const turnId = lastAnswer?.turnId;
    if (phase !== 'idle' || !activeProfile || !activeChatId || !turnId || !lastAnswer?.live) return;
    if (!lastAnswer.model?.startsWith('openai_compat:') || learnAsked.current.has(turnId)) return;
    learnAsked.current.add(turnId);
    const messageId = lastAnswer.id;
    learnFromTurn(activeProfile.id, activeChatId, turnId)
      .then((result) => {
        applyProfile(result.profile);
        if (result.learned.length) setLearned((now) => ({ ...now, [messageId]: result.learned }));
      })
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, activeProfile?.id, activeChatId, lastAnswer?.id, lastAnswer?.live]);

  // As an online answer from the books ends, one or two questions to ask next. Offline it is
  // not asked: the laptop's model never writes them.
  useEffect(() => {
    const turnId = lastAnswer?.turnId;
    if (phase !== 'idle' || !activeProfile || !activeChatId || !turnId || !fromBooks) return;
    if (!lastAnswer?.model?.startsWith('openai_compat:') || nextAsked.current.has(turnId)) return;
    nextAsked.current.add(turnId);
    const messageId = lastAnswer.id;
    nextQuestions(activeProfile.id, activeChatId, turnId)
      .then((result) => {
        if (result.questions.length) setNext((now) => ({ ...now, [messageId]: result.questions }));
      })
      .catch(() => nextAsked.current.delete(turnId));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, activeProfile?.id, activeChatId, lastAnswer?.id, fromBooks]);

  if (isLoading) {
    return <div className={styles.loading} aria-busy="true" aria-label="Loading profile" />;
  }

  if (!activeProfile) {
    return <Navigate to="/profiles" replace />;
  }

  const mode = windowWidth >= 1200 ? 'full' : windowWidth >= 1024 ? 'rail' : 'drawer';

  const handleSwitch = () => {
    writeStoredChatId(activeProfile.id, null);
    setActiveProfile(null);
    navigate('/profiles', { state: { from: 'chat' } });
  };

  const nudge = !activeProfile.onboarded && asksForPreferences(activeProfile);
  const sidebarProps = {
    profile: {
      name: activeProfile.name,
      animal: animalOf(activeProfile.animalId),
      classNum: activeProfile.classNum,
    },
    chats,
    activeChatId,
    isPreferencesOpen: editingAbout,
    onNewChat: () => {
      setShowPractice(false);
      setEditingAbout(false);
      newChat();
      setDrawerOpen(false);
    },
    onOpenChat: (id: string) => {
      setShowPractice(false);
      setEditingAbout(false);
      openChat(id);
      setDrawerOpen(false);
    },
    onSwitch: handleSwitch,
    onPractice: undefined,
    onAboutMe: () => {
      setEditingAbout(true);
      setDrawerOpen(false);
      // Opening My Preferences answers the nudge.
      if (nudge) void updateActive({ onboarded: true }).catch(() => {});
    },
    // Said "I'm in" and then skipped "Tell me about you": the mascot points at My Preferences
    // until it is opened or closed (#32: never for a student who chose to explore first).
    nudge,
    onDismissNudge: () => void updateActive({ onboarded: true }).catch(() => {}),
  };

  const isEmpty = shown.length === 0;

  const arrive = (location.state as { arrive?: string } | null)?.arrive;

  const undoLearned = async (items: LearnedItem[]) => {
    const said = (kind: LearnedItem['kind'], text: string) =>
      items.some((item) => item.kind === kind && item.text.toLowerCase() === text.toLowerCase());
    await updateActive({
      interests: activeProfile.interests.filter((interest) => !said('interest', interest)),
      notes: activeProfile.notes.filter((note) => !said('note', note)),
    });
  };
  const askNext: Ask = (question, options) => askNewQuestion(question, 'text', options);
  // Back after a break: the chat's last message is old, and nothing has been asked since.
  const lastAt = lastMessage?.at ?? 0;
  const welcomeBack =
    activeChat && activeChatId && lastAt > 0 && Date.now() - lastAt > WELCOME_BACK_AFTER_MS;
  const openPractice = () => setShowPractice(true);
  const learnedHere = lastAnswer ? learned[lastAnswer.id] : undefined;
  const footer = (
    <>
      {learnedHere && lastAnswer && (
        <LearnedLine
          key={`learned:${lastAnswer.id}`}
          items={learnedHere}
          busy={phase !== 'idle'}
          onUndo={() => undoLearned(learnedHere)}
        />
      )}
      {lastAnswer && next[lastAnswer.id] && (
        <AskNext
          questions={next[lastAnswer.id] ?? []}
          onAsk={(question) => askNext(question)}
          busy={phase !== 'idle'}
        />
      )}
      {welcomeBack && (
        <WelcomeBack
          name={activeProfile.name}
          topic={activeChat.title}
          place={placeIn(lastAnswer?.rawSources?.[0])}
          lastUsed={lastAt}
          onAsk={(question) => askNext(question, { keepPages: true })}
          onNewChat={newChat}
          busy={phase !== 'idle'}
        />
      )}
    </>
  );
  const lastChat = isEmpty && chats[0] ? chats[0] : undefined;

  return (
    <div className={[styles.chat, arrive && styles.arriving].filter(Boolean).join(' ')}>
      {mode !== 'drawer' && (
        <ChatSidebar
          {...sidebarProps}
          variant={mode}
          onExpand={() => setDrawerOpen(true)}
        />
      )}

      <main className={styles.main}>
        <div className={styles.top}>
          {mode === 'drawer' && (
            <IconButton
              label="Show Recent Chats"
              className={styles.menu}
              onClick={() => setDrawerOpen(true)}
            >
              <PanelLeftOpen aria-hidden="true" />
            </IconButton>
          )}
          <VoiceControl
            voiceOn={voiceSettings.voiceOn}
            speed={voiceSettings.speed}
            onVoice={(voiceOn) => setVoiceSettings({ voiceOn })}
            onSpeed={(speed) => setVoiceSettings({ speed })}
          />
          <OnlineStatus state={online.state} onToggle={online.setEnabled} />
        </div>

        {showPractice && !editingAbout ? (
          <MyPractice
            profileId={activeProfile.id}
            name={activeProfile.name}
            onClose={() => setShowPractice(false)}
          />
        ) : editingAbout ? (
          <GetToKnowYou
            name={activeProfile.name}
            voiceOn={voiceSettings.voiceOn}
            initial={{
              interests: activeProfile.interests,
              hobbies: activeProfile.hobbies,
              favouriteGames: activeProfile.favouriteGames,
              moviePreferences: activeProfile.moviePreferences,
              explainStyle: activeProfile.explainStyle,
              notes: activeProfile.notes,
            }}
            onCancel={() => setEditingAbout(false)}
            onDone={async (about) => {
              await saveAbout(about);
              setEditingAbout(false);
            }}
          />
        ) : isRestoringChat ? (
          <div className={styles.loading} aria-busy="true" aria-label="Loading chat" />
        ) : (
        <>
        <MessageList
          conversationId={activeChatId}
          messages={messages}
          thinking={thinking}
          error={error}
          speechNotice={speechNotice}
          speakingId={speakingId}
          spokeToEnd={spokeToEnd}
          spokenWord={spokenWord}
          onReadingAway={setReadingAway}
          jumpToReading={jumpToReading}
          busy={phase !== 'idle'}
          animal={animalOf(activeProfile.animalId)}
          onSpeak={speak}
          onStopSpeaking={stopSpeaking}
          onExplainSimpler={(_about, turnId) =>
            askNewQuestion('Can you explain this simpler?', 'text', {
              keepPages: true,
              ...(turnId ? { simplifyTurnId: turnId } : {}),
            })
          }
          onRetry={retryAllowed ? () => {
            const last = messages.at(-1);
            if (last && last.role === 'student') {
              if (last.practiceTurnId) {
                void ask(last.text, 'text', { keepPages: true, practiceAnswer: true, practiceTurnId: last.practiceTurnId });
              } else {
                askNewQuestion(last.text);
              }
            }
          } : undefined}
          footer={footer}
          renderPractice={(message, question, isActiveTurn, explanation) =>
            activeChatId && message.turnId ? (
              <PracticeCard
                key={`practice:${message.id}`}
                cardId={message.id}
                question={question}
                explanation={explanation}
                isActiveTurn={isActiveTurn}
                offline={!(online.state?.online ?? message.model?.startsWith('openai_compat:'))}
                busy={phase !== 'idle'}
                onStopSpeaking={stopSpeaking}
                onWaiting={(waiting) => setCardWaiting(message.id, waiting)}
                collapseSignal={practiceCollapse}
                onAnswer={(reply) => {
                  foldWaitingCards(message.id);
                  return answerPractice(activeProfile.id, activeChatId, message.turnId ?? '', question, reply);
                }}
                onExplain={(reply, attemptId) => {
                  foldWaitingCards(message.id);
                  if (attemptId && message.turnId) setPracticeAttempt?.(message.turnId, { attemptId, selfCheck: null });
                  void ask(`My answer: ${reply}`, 'text', { keepPages: true, practiceAnswer: true, practiceTurnId: message.turnId });
                }}
                onSelfCheck={(attemptId, gotIt) => {
                  if (message.turnId) setPracticeAttempt?.(message.turnId, { attemptId, selfCheck: gotIt ? 'got_it' : 'missed' });
                  selfCheckPractice(activeProfile.id, attemptId, gotIt).catch(() => {});
                }}
                onHint={() =>
                  practiceHint(activeProfile.id, activeChatId, message.turnId ?? '', question)
                }
                onProgress={openPractice}
              />
            ) : null
          }
          beforeActionsFor={lastAnswer?.id}
          beforeActions={
            lastAnswer && fromBooks ? (
              <LearnActions
                key={`actions:${lastAnswer.id}`}
                interests={[
                  ...activeProfile.interests,
                  ...activeProfile.favouriteGames,
                  ...activeProfile.hobbies,
                  ...activeProfile.moviePreferences,
                ]}
                answerCount={answerCount - 1}
                onAsk={askNext}
                onProgress={openPractice}
                hasPractice={Boolean(practice)}
                offline={!(online.state?.online ?? lastAnswer.model?.startsWith('openai_compat:'))}
                busy={phase !== 'idle'}
              />
            ) : undefined
          }
        />

        <MessageComposer
          key={activeChatId ?? 'new'}
          onSend={(text, mode) => askNewQuestion(text, mode)}
          busy={phase !== 'idle'}
          isEmpty={isEmpty}
          profileName={activeProfile.name}
          isSpeaking={Boolean(speakingId)}
          onStopSpeaking={stopSpeaking}
          quiet={practiceWaiting}
          onMicStart={() => foldWaitingCards()}
          nowReading={
            // Kept mounted, so it can fade out when the voice stops.
            <NowReading
              line={speakingId ? readingAway : null}
              onJump={() => setJumpToReading((n) => n + 1)}
              onStop={stopSpeaking}
            />
          }
          lastChat={
            lastChat ? { title: lastChat.title, onOpen: () => openChat(lastChat.id) } : undefined
          }
        />
        </>
        )}
      </main>

      <Drawer
        open={drawerOpen && mode !== 'full'}
        onClose={() => setDrawerOpen(false)}
        label="Chats and profile"
      >
        <ChatSidebar {...sidebarProps} variant="full" />
      </Drawer>
    </div>
  );
}
