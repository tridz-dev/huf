import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.tsx';
import { AppErrorBoundary } from './components/common/AppErrorBoundary';
import './index.css';
import './pwa/registerSW';
import { initTheme } from './lib/personalization';
import { initEmbedTheme } from './embed/theme';
import { initEmbedHostUi, routeToastsToHost } from './embed/hostUi';
import { toast as sonnerToast } from 'sonner';
import { toast as editorToast } from './lib/toast';
import { isEmbedPath } from './embed/bridge';

initTheme();
// Host UI listener first: host.init answers the guest.ready that initEmbedTheme sends.
if (isEmbedPath()) {
  initEmbedHostUi();
  routeToastsToHost(sonnerToast as unknown as Record<string, unknown>, editorToast as unknown as Record<string, unknown>);
}
initEmbedTheme();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppErrorBoundary>
      <App />
    </AppErrorBoundary>
  </StrictMode>
);
