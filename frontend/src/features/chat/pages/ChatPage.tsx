import { PanelLeftOpen } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import Drawer from '../../../shared/components/Drawer';
import IconButton from '../../../shared/components/IconButton';
import { animalOf } from '../../../shared/utils/animals';
import { useProfileStore } from '../../profiles/profileStore';
import ChatSidebar from '../components/ChatSidebar';
import MessageComposer from '../components/MessageComposer';
import MessageList from '../components/MessageList';
import OnlineStatus from '../components/OnlineStatus';
import VoiceControl from '../components/VoiceControl';
import { useChatStore } from '../chatStore';
import { useOnline } from '../useOnline';
import styles from './ChatPage.module.css';

export default function ChatPage() {
  const { activeProfile, setActiveProfile } = useProfileStore();
  const {
    chats,
    activeChatId,
    activeChat,
    phase,
    thinking,
    error,
    speechNotice,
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
    onNewChat: () => {
      newChat();
      setDrawerOpen(false);
    },
    onOpenChat: (id: string) => {
      openChat(id);
      setDrawerOpen(false);
    },
    onSwitch: handleSwitch,
  };

  const messages = activeChat?.messages ?? [];
  const isEmpty = messages.length === 0;

  const location = useLocation();
  const arrive = (location.state as { arrive?: string } | null)?.arrive;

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

        <MessageList
          conversationId={activeChatId}
          messages={messages}
          thinking={thinking}
          error={error}
          speechNotice={speechNotice}
          speakingId={speakingId}
          spokenWord={spokenWord}
          busy={phase !== 'idle'}
          animal={animalOf(activeProfile.animalId)}
          onSpeak={speak}
          onStopSpeaking={stopSpeaking}
          onExplainSimpler={() => void ask('Can you explain this simpler?')}
          onRetry={retryAllowed ? () => {
            const last = messages.at(-1);
            if (last && last.role === 'student') {
              void ask(last.text);
            }
          } : undefined}
        />

        <MessageComposer
          key={activeChatId ?? 'new'}
          onSend={(text, mode) => void ask(text, mode)}
          busy={phase !== 'idle'}
          isEmpty={isEmpty}
          profileName={activeProfile.name}
          isSpeaking={Boolean(speakingId)}
          onStopSpeaking={stopSpeaking}
        />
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
