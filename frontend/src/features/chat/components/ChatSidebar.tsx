import { PanelLeftOpen, Plus, Settings2, ShieldCheck, SlidersHorizontal } from 'lucide-react';
import { useId, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useProfileStore } from '../../profiles/profileStore';
import { writeStoredChatId } from '../chatStore';
import { Avatar } from '../../profiles/components/Avatar';
import type { Animal } from '../../../shared/utils/animals';
import Button from '../../../shared/components/Button';
import IconButton from '../../../shared/components/IconButton';
import ChatHistoryList from './ChatHistoryList';
import PreferencesNudge from './PreferencesNudge';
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
  // The mascot's ask over My Preferences, and putting it away.
  nudge?: boolean;
  onDismissNudge?: () => void;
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
  nudge = false,
  onDismissNudge,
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
        <IconButton label="Account and Privacy" onClick={() => navigate('/privacy')}>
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

      {/* The student's own: preferences, account and privacy, and who is using the app. */}
      {nudge && onAboutMe && !isPreferencesOpen && (
        <PreferencesNudge onDismiss={() => onDismissNudge?.()} />
      )}

      <div className={styles.footer}>
        {onAboutMe && (
          <Button
            variant="text"
            className={[
              styles.footerLink,
              styles.preferencesLink,
              isPreferencesOpen && styles.footerLinkActive,
              nudge && !isPreferencesOpen && styles.footerLinkNudged,
            ]
              .filter(Boolean)
              .join(' ')}
            icon={<SlidersHorizontal aria-hidden="true" />}
            onClick={onAboutMe}
          >
            My Preferences
          </Button>
        )}
        <Button
          variant="text"
          className={`${styles.footerLink} ${styles.privacyLink}`}
          icon={<ShieldCheck aria-hidden="true" />}
          onClick={() => navigate('/privacy')}
        >
          Account &amp; Privacy
        </Button>
        <Button
          variant="text"
          className={styles.footerLink}
          icon={<Settings2 aria-hidden="true" />}
          onClick={() => navigate('/settings')}
        >
          Profile Settings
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
      </div>
    </aside>
  );
}

export default ChatSidebar;
