import { PanelLeftOpen } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { readAboutReply } from '../../../api/endpoints/profiles';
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
import FirstChat, { type AboutAsked } from '../../practice/FirstChat';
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
import ChatSidebar from '../components/ChatSidebar';
import MessageComposer from '../components/MessageComposer';
import MessageList from '../components/MessageList';
import OnlineStatus from '../components/OnlineStatus';
import VoiceControl from '../components/VoiceControl';
import { useChatStore } from '../chatStore';
import { useOnline } from '../useOnline';
import { usePreferenceCapture } from '../usePreferenceCapture';
import styles from './ChatPage.module.css';

export default function ChatPage() {
  const { activeProfile, setActiveProfile, saveAbout, updateActive, applyProfile } =
    useProfileStore();
  const { preferences, missingFields, capturePreference } = usePreferenceCapture();

  // Read preferences and missing fields for progressive profiling
  useEffect(() => {
    if (!activeProfile) return;
    if (missingFields.length > 0) {
      console.debug(
        `[ProgressiveProfiling] Loaded profile "${activeProfile.name}" with missing fields:`,
        missingFields,
        preferences,
      );
    }
    // Wire capturePreference for progressive profiling in conversation
    if (typeof window !== 'undefined') {
      (window as unknown as { capturePreference?: typeof capturePreference }).capturePreference =
        capturePreference;
    }
  }, [activeProfile, missingFields, preferences, capturePreference]);
  const {
    chats,
    activeChatId,
    activeChat,
    phase,
    thinking,
    error,
    retryAllowed,
    voiceSettings,
    speakingId,
    spokenWord,
    openChat,
    newChat,
    ask,
    speak,
    stopSpeaking,
    setVoiceSettings,
  } = useChatStore();
  // Asked again as each answer starts and ends, so a fallback to the laptop's model shows at once.
  const online = useOnline(phase);

  const navigate = useNavigate();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [windowWidth, setWindowWidth] = useState(
    typeof window !== 'undefined' ? window.innerWidth : 1200,
  );

  useEffect(() => {
    const handleResize = () => setWindowWidth(window.innerWidth);
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  // About me, opened from the sidebar to change the answers and what the tutor remembers.
  const [editingAbout, setEditingAbout] = useState(false);
  // What the online tutor learned from each answer's question, by answer, with an undo.
  const [learned, setLearned] = useState<Record<string, LearnedItem[]>>({});
  const learnAsked = useRef(new Set<string>());
  // What the student could ask next, by answer: online only, asked for once per answer.
  const [next, setNext] = useState<Record<string, string[]>>({});
  const nextAsked = useRef(new Set<string>());

  const shown = activeChat?.messages ?? [];
  const lastMessage = shown.at(-1);
  const lastAnswer = lastMessage?.role === 'tutor' ? lastMessage : undefined;
  // An answer from no textbook page ("not in your books") has nothing to build on.
  const fromBooks = Boolean(lastAnswer?.rawSources?.length);
  // Your turn: the practice question the latest answer ends with, once it is complete.
  const practice =
    phase === 'idle' && lastAnswer?.turnId && activeChatId
      ? splitPractice(lastAnswer.text).question
      : null;
  // The student's practice answer the tutor is explaining (no verdict): after that answer,
  // the student says whether they had it. `at` is the number of answers it appears at.
  const [selfCheckFor, setSelfCheckFor] = useState<
    { attemptId: string | null; at: number; reply: string } | null
  >(null);
  // My practice, opened from the sidebar or after a practice answer.
  const [showPractice, setShowPractice] = useState(false);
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

  if (!activeProfile) {
    return <Navigate to="/profiles" replace />;
  }

  const mode = windowWidth >= 1200 ? 'full' : windowWidth >= 1024 ? 'rail' : 'drawer';

  const handleSwitch = () => {
    setActiveProfile(null);
    navigate('/profiles', { state: { from: 'chat' } });
  };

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
    onAboutMe: activeProfile.onboarded
      ? () => {
          setEditingAbout(true);
          setDrawerOpen(false);
        }
      : undefined,
  };

  const messages = activeChat?.messages ?? [];
  const isEmpty = messages.length === 0;

  const location = useLocation();
  const arrive = (location.state as { arrive?: string } | null)?.arrive;

  // The first chat asks what the student skipped as the profile was made, once.
  const firstChat = !activeProfile.onboarded && !editingAbout;
  const toAsk: AboutAsked[] = [
    // Any of hobbies, interests, games or movies counts: what they enjoy was asked.
    ...(activeProfile.interests.length ||
    activeProfile.hobbies.length ||
    activeProfile.favouriteGames.length ||
    activeProfile.moviePreferences.length
      ? []
      : (['interests'] as const)),
    ...(activeProfile.explainStyle ? [] : (['style'] as const)),
  ];
  const gettingToKnow = firstChat || editingAbout;
  const undoLearned = async (items: LearnedItem[]) => {
    const said = (kind: LearnedItem['kind'], text: string) =>
      items.some((item) => item.kind === kind && item.text.toLowerCase() === text.toLowerCase());
    await updateActive({
      interests: activeProfile.interests.filter((interest) => !said('interest', interest)),
      notes: activeProfile.notes.filter((note) => !said('note', note)),
    });
  };
  const askNext: Ask = (question, options) => void ask(question, 'text', options);
  // Back after a break: the chat's last message is old, and nothing has been asked since.
  const lastAt = lastMessage?.at ?? 0;
  const welcomeBack =
    activeChat && activeChatId && lastAt > 0 && Date.now() - lastAt > WELCOME_BACK_AFTER_MS;
  const selfCheck =
    selfCheckFor && selfCheckFor.at === answerCount
      ? (gotIt: boolean) => {
          if (selfCheckFor.attemptId) {
            selfCheckPractice(activeProfile.id, selfCheckFor.attemptId, gotIt).catch(() => {});
          }
        }
      : undefined;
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
      {practice && lastAnswer?.turnId && activeChatId && (
        <PracticeCard
          // Each footer part has its own key: siblings sharing one are told apart by nothing,
          // and React then adds a copy on every re-render (the card repeated, 20 Nov 2026).
          key={`practice:${lastAnswer.id}`}
          question={practice}
          busy={phase !== 'idle'}
          onAnswer={(reply) =>
            answerPractice(activeProfile.id, activeChatId, lastAnswer.turnId ?? '', practice, reply)
          }
          onExplain={(reply, attemptId) => {
            // Shown in the chat as the student's answer, and stored; the backend never puts it
            // to the model (asked to, a small model calls a wrong answer right). The tutor only
            // explains the right answer, and the student compares.
            setSelfCheckFor({ attemptId, at: answerCount + 1, reply });
            void ask(`My answer: ${reply}`, 'text', { keepPages: true, practiceAnswer: true });
          }}
          onSelfCheck={(attemptId, gotIt) => {
            selfCheckPractice(activeProfile.id, attemptId, gotIt).catch(() => {});
          }}
          onHint={() =>
            practiceHint(activeProfile.id, activeChatId, lastAnswer.turnId ?? '', practice)
          }
          onProgress={openPractice}
        />
      )}
      {lastAnswer && fromBooks && (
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
          onSelfCheck={selfCheck}
          reply={selfCheck ? selfCheckFor?.reply : undefined}
          onProgress={openPractice}
          hasPractice={Boolean(practice)}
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

        {showPractice && !gettingToKnow ? (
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
        ) : firstChat ? (
          <FirstChat
            key={activeProfile.id}
            name={activeProfile.name}
            animal={animalOf(activeProfile.animalId)}
            ask={toAsk}
            classNum={activeProfile.classNum}
            voiceOn={voiceSettings.voiceOn}
            isSpeaking={Boolean(speakingId)}
            onStopSpeaking={stopSpeaking}
            onRead={async (asked, reply) => {
              const read = await readAboutReply(activeProfile.id, asked, reply);
              applyProfile(read.profile);
              return read;
            }}
            onDone={async () => {
              await updateActive({ onboarded: true });
            }}
            onQuestion={async (text, inputMode) => {
              await updateActive({ onboarded: true });
              void ask(text, inputMode);
            }}
          />
        ) : (
        <>
        <MessageList
          conversationId={activeChatId}
          messages={messages}
          thinking={thinking}
          error={error}
          speakingId={speakingId}
          spokenWord={spokenWord}
          busy={phase !== 'idle'}
          animal={animalOf(activeProfile.animalId)}
          onSpeak={speak}
          onStopSpeaking={stopSpeaking}
          onExplainSimpler={() => void ask('Can you explain this simpler?', 'text', { keepPages: true })}
          onRetry={retryAllowed ? () => {
            const last = messages.at(-1);
            if (last && last.role === 'student') {
              void ask(last.text);
            }
          } : undefined}
          footer={footer}
          practiceFor={practice ? lastAnswer?.id : undefined}
          beforeActionsFor={lastAnswer?.id}
          beforeActions={
            lastAnswer && next[lastAnswer.id] ? (
              <AskNext
                questions={next[lastAnswer.id] ?? []}
                onAsk={(question) => askNext(question)}
                busy={phase !== 'idle'}
              />
            ) : undefined
          }
        />

        <MessageComposer
          key={activeChatId ?? 'new'}
          onSend={(text, mode) => void ask(text, mode)}
          busy={phase !== 'idle'}
          isEmpty={isEmpty}
          profileName={activeProfile.name}
          isSpeaking={Boolean(speakingId)}
          onStopSpeaking={stopSpeaking}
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
