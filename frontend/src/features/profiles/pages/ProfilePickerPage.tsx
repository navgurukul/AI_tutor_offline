import { useNavigate } from 'react-router-dom';
import { animalOf } from '../../../shared/utils/animals';
import { AddProfileCard, ProfileCard } from '../components/ProfileCard';
import { useProfileStore } from '../profileStore';
import type { UserProfile } from '../profileTypes';
import styles from './ProfilePickerPage.module.css';
import screen from './Screen.module.css';

export default function ProfilePickerPage() {
  const { profiles, setActiveProfile } = useProfileStore();
  const navigate = useNavigate();

  const handleSelectProfile = (profile: UserProfile) => {
    setActiveProfile(profile);
    navigate('/chat');
  };

  const handleNewProfile = () => {
    navigate('/new-profile');
  };

  return (
    <main className={screen.centred}>
      <h1 className={`h1 ${styles.title}`}>Who&rsquo;s learning today?</h1>
      <ul className={styles.cards}>
        {profiles.map((profile) => (
          <li key={profile.id}>
            <ProfileCard
              name={profile.name}
              animal={animalOf(profile.animalId)}
              classNum={profile.classNum ?? (profile as unknown as { classLevel?: number | string }).classLevel}
              onClick={() => handleSelectProfile(profile)}
            />
          </li>
        ))}
        <li>
          <AddProfileCard onClick={handleNewProfile} />
        </li>
      </ul>
    </main>
  );
}
