import { useEffect, useMemo } from 'react';

import { AppController } from './app/controller';
import { hasBridge } from './lib/bridge';
import { useStore } from './lib/store';
import {
  AccessCodeScreen,
  FatalScreen,
  LeftScreen,
  LoginScreen,
  NoticeScreen,
  PreflightScreen,
  ServerScreen,
  WaitingScreen,
} from './screens/EntryScreens';
import { ExamScreen } from './screens/ExamScreen';

export function App() {
  const app = useMemo(() => new AppController(), []);
  const state = useStore(app.store);

  useEffect(() => {
    if (hasBridge()) void app.boot();
  }, [app]);

  if (!hasBridge()) {
    return (
      <main className="entry">
        <section className="card">
          <h1>SecureC Exam</h1>
          <p role="alert">This page is part of the SecureC Exam desktop application and cannot be used in a browser.</p>
        </section>
      </main>
    );
  }

  const props = { app, state };
  switch (state.phase) {
    case 'boot':
      return (
        <main className="entry">
          <p role="status">Starting</p>
        </main>
      );
    case 'server':
      return <ServerScreen {...props} />;
    case 'login':
      return <LoginScreen {...props} />;
    case 'access':
      return <AccessCodeScreen {...props} />;
    case 'preflight':
      return <PreflightScreen {...props} />;
    case 'notice':
      return <NoticeScreen {...props} />;
    case 'waiting':
      return <WaitingScreen {...props} />;
    case 'exam':
      return state.runtime ? <ExamScreen app={app} runtime={state.runtime} /> : null;
    case 'left':
      return <LeftScreen {...props} />;
    default:
      return <FatalScreen {...props} />;
  }
}
