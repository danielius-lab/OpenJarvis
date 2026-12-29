import { useEffect, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router';
import { ApprovalBell } from './ApprovalBell';
import { Sidebar } from './Sidebar/Sidebar';
import { SystemPulse } from './SystemPulse';
import { useAppStore } from '../lib/store';
import { checkHealth } from '../lib/api';
import { codespacePage, isOff, OFF_EVENT, showOff } from '../lib/power';

export function Layout() {
  const sidebarOpen = useAppStore((s) => s.sidebarOpen);
  const [apiReachable, setApiReachable] = useState<boolean | null>(null);
  const [off, setOff] = useState(false);
  const startPage = codespacePage(window.location.hostname);

  useEffect(() => {
    let silentSince: number | null = null;
    const turnedOff = (now: boolean) => {
      setOff(now);
      showOff(now);
    };
    const check = () =>
      checkHealth().then((ok) => {
        setApiReachable(ok);
        silentSince = ok ? null : silentSince ?? Date.now();
        turnedOff(!!startPage && isOff(silentSince, Date.now()));
      });
    const onOff = () => {
      setApiReachable(false);
      silentSince = 0;
      turnedOff(true);
    };
    window.addEventListener(OFF_EVENT, onOff);
    check();
    const interval = setInterval(check, 30000);
    const onFocus = () => check();
    window.addEventListener('focus', onFocus);
    return () => {
      clearInterval(interval);
      window.removeEventListener('focus', onFocus);
      window.removeEventListener(OFF_EVENT, onOff);
    };
  }, [startPage]);

  const navigate = useNavigate();
  // Jarvis's own page and his memory are a dark control room in every theme.
  const controlRoom = ['/', '/memory'].includes(useLocation().pathname);

  return (
    <div
      className={`flex flex-col h-full w-full overflow-hidden relative ${controlRoom ? 'dark' : ''}`}
      style={{ paddingTop: '3px', background: 'var(--color-bg)', color: 'var(--color-text)' }}
    >
      <div className="hud-backdrop" aria-hidden="true" />
      <SystemPulse apiReachable={apiReachable} />
      <ApprovalBell />

      {/* Health check banner */}
      {apiReachable === false && (
        <div
          className="flex items-center gap-3 px-4 py-2 text-sm shrink-0"
          style={{
            background: 'color-mix(in srgb, var(--color-error) 8%, transparent)',
            borderBottom: '1px solid color-mix(in srgb, var(--color-error) 15%, transparent)',
            color: 'var(--color-text)',
          }}
        >
          <span
            className="w-1.5 h-1.5 rounded-full shrink-0"
            style={{ background: 'var(--color-error)' }}
          />
          <span>{off ? 'Jarvis is off. Clap twice, or' : 'Cannot reach OpenJarvis backend'}</span>
          {off && startPage ? (
            <a
              href={startPage}
              target="_blank"
              rel="noopener noreferrer"
              className="text-sm underline -ml-2 shrink-0"
              style={{ color: 'var(--color-accent)' }}
            >
              start him here
            </a>
          ) : (
            <button
              onClick={() => navigate('/settings')}
              className="text-sm underline cursor-pointer ml-auto shrink-0"
              style={{ color: 'var(--color-accent)' }}
            >
              Change URL
            </button>
          )}
        </div>
      )}

      <div className="flex flex-1 min-h-0 relative z-10">
        <Sidebar />
        {sidebarOpen && (
          <div
            className="fixed inset-0 z-20 bg-black/40 md:hidden"
            onClick={() => useAppStore.getState().setSidebarOpen(false)}
          />
        )}
        <main className="flex-1 flex flex-col min-w-0 h-full relative overflow-hidden" style={{ background: 'transparent' }}>
          <div className="flex-1 flex flex-col min-w-0 min-h-0 relative z-[2]">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
