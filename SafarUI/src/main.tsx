import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles/global.css';
import { AuthGate } from './components/AuthGate';
import { SafarErrorBoundary } from './components/AsyncStateBoundary';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <SafarErrorBoundary>
      <AuthGate />
    </SafarErrorBoundary>
  </StrictMode>
);
