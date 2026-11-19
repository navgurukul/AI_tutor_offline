import { HashRouter } from 'react-router-dom';
import SetupGate from '../features/setup/SetupGate';
import AppProviders from './providers/AppProviders';
import AppRoutes from './routes';

export function App() {
  return (
    // Outermost, so nothing asks tutor-api for anything while the first start downloads.
    <SetupGate>
      <HashRouter>
        <AppProviders>
          <AppRoutes />
        </AppProviders>
      </HashRouter>
    </SetupGate>
  );
}

export default App;
