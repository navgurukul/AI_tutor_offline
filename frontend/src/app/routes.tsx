import { Navigate, Route, Routes } from 'react-router-dom';
import ChatPage from '../features/chat/pages/ChatPage';
import PrivacyGate from '../features/privacy/PrivacyGate';
import PrivacyPage from '../features/privacy/PrivacyPage';
import CreateProfilePage from '../features/profiles/pages/CreateProfilePage';
import ProfilePickerPage from '../features/profiles/pages/ProfilePickerPage';
import ProfileSettingsPage from '../features/profiles/pages/ProfileSettingsPage';
import WelcomePage from '../features/profiles/pages/WelcomePage';
import ScreenLayout from './ScreenLayout';

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<ScreenLayout />}>
        <Route path="/" element={<WelcomePage />} />
        <Route path="/welcome" element={<WelcomePage />} />
        <Route path="/profiles" element={<ProfilePickerPage />} />
        <Route path="/new-profile" element={<CreateProfilePage />} />
        <Route
          path="/chat"
          element={
            <PrivacyGate>
              <ChatPage />
            </PrivacyGate>
          }
        />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/settings" element={<ProfileSettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export default AppRoutes;
