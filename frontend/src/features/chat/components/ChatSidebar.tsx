import { PanelLeftOpen, Plus, ShieldCheck } from 'lucide-react';
import { useId, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useProfileStore } from '../../profiles/profileStore';
import { writeStoredChatId } from '../chatStore';
import { Avatar } from '../../profiles/components/Avatar';
import type { Animal } from '../../../shared/utils/animals';
import Button from '../../../shared/components/Button';
import IconButton from '../../../shared/components/IconButton';
import ChatHistoryList from './ChatHistoryList';
import styles from './Sidebar.module.css';

interface ChatSidebarProps {
  variant?: 'full' | 'rail';
  profile: { name: string; animal: Animal; classNum?: number | string | null };
  chats: { id: string; title: string }[];
  activeChatId?: string | null;
  onNewChat?: () => void;
  onOpenChat?: (id: string) => void;
  onSwitch?: () => void;
  onExpand?: () => void;
  // Opens the getting-to-know-you chat again, to change what the tutor knows.
  onAboutMe?: () => void;
  // Opens My practice: every practice answer and how it went.
  onPractice?: () => void;
  isPreferencesOpen?: boolean;
}

export function ChatSidebar({
  variant = 'full',
  profile,
  chats,
  activeChatId,
  onNewChat,
  onOpenChat,
  onSwitch,
  onExpand,
  onAboutMe,
  isPreferencesOpen = false,
}: ChatSidebarProps) {
  const labelId = useId();
  const navigate = useNavigate();
  const { activeProfile, setActiveProfile } = useProfileStore();
  const [spins, setSpins] = useState(0);

  const handleNewChat = () => {
    setSpins((s) => s + 1);
    onNewChat?.();
  };

  const handleSwitch = () => {
    if (activeProfile?.id) {
      writeStoredChatId(activeProfile.id, null);
    }
    setActiveProfile(null);
    navigate('/profiles', { state: { from: 'chat' } });
    onSwitch?.();
  };

  if (variant === 'rail') {
    return (
      <aside
        className={`${styles.sidebar} ${styles.rail}`}
        aria-label="Chats and profile"
        data-inspect="SidebarRail"
      >
        <IconButton label="Show Recent Chats" onClick={onExpand}>
          <PanelLeftOpen aria-hidden="true" />
        </IconButton>
        <IconButton label="New Chat" onClick={handleNewChat}>
          <span className={styles.plusTurn}>
            <Plus
              className={spins > 0 ? (spins % 2 ? styles.spinA : styles.spinB) : undefined}
              aria-hidden="true"
            />
          </span>
        </IconButton>
        <IconButton label="Privacy" onClick={() => navigate('/privacy')}>
          <ShieldCheck aria-hidden="true" />
        </IconButton>
        <button
          type="button"
          className={styles.railSwitch}
          onClick={handleSwitch}
          aria-label={`Switch profile. You are ${profile.name}${profile.classNum ? `, Class ${profile.classNum}` : ''}`}
        >
          <Avatar animal={profile.animal} size="sm" />
          <span className="caption">Switch</span>
        </button>
      </aside>
    );
  }

  const plusIcon = (
    <span className={styles.plusTurn}>
      <Plus
        className={spins > 0 ? (spins % 2 ? styles.spinA : styles.spinB) : undefined}
        aria-hidden="true"
      />
    </span>
  );

  return (
    <aside className={styles.sidebar} aria-label="Chats and profile" data-inspect="Sidebar">
      <Button
        variant="outline"
        block
        className={styles.newChat}
        icon={plusIcon}
        onClick={handleNewChat}
      >
        New Chat
      </Button>

      <nav className={styles.history} aria-labelledby={labelId}>
        <h2 className={`label ${styles.label}`} id={labelId}>
          Recent chats
        </h2>
        <ChatHistoryList
          chats={chats}
          activeChatId={activeChatId}
          isPreferencesOpen={isPreferencesOpen}
          onOpenChat={onOpenChat}
        />
      </nav>

      {onAboutMe && (
        <Button
          variant="text"
          className={[styles.aboutMe, isPreferencesOpen && styles.aboutMeActive]
            .filter(Boolean)
            .join(' ')}
          onClick={onAboutMe}
        >
          ✏️ What I enjoy
        </Button>
      )}
      <Button
        variant="text"
        className={styles.privacyLink}
        icon={<ShieldCheck aria-hidden="true" />}
        onClick={() => navigate('/privacy')}
      >
        Privacy
      </Button>

      <div className={styles.profile}>
        <Avatar animal={profile.animal} size="sm" />
        <div className={styles.profileInfo}>
          <p className={`text-sm weight-bold ${styles.name}`}>{profile.name}</p>
          {profile.classNum && (
            <span className={`caption ${styles.classLabel}`}>Class {profile.classNum}</span>
          )}
        </div>
        <Button variant="ghost" onClick={handleSwitch}>
          Switch
        </Button>
      </div>
    </aside>
  );
}

export default ChatSidebar;
