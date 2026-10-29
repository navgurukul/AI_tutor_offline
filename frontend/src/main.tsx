import '@fontsource/baloo-2/700.css';
import '@fontsource/baloo-2/800.css';
import '@fontsource/mukta/400.css';
import '@fontsource/mukta/500.css';
import '@fontsource/mukta/700.css';
import '@fontsource/jetbrains-mono/700.css';
import 'katex/dist/katex.min.css';
import './styles/tokens.css';
import './styles/base.css';
import './styles/type.css';

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { App } from './app/App';
import { onDeviceSpeech } from './features/voice/onDeviceSpeech';

const root = document.getElementById('root');
if (!root) throw new Error('index.html has no #root element.');

// Offline dictation in Chrome needs its language pack: check for it now, and install it on the
// student's first click so it is ready before they first tap the mic.
onDeviceSpeech.prepare();

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
