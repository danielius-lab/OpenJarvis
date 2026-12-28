import { useEffect, useState } from 'react';
import { describeState, fetchUpdateInfo, type UpdateInfo } from '../../lib/update-status';
import { Section, SettingRow } from './parts';

/** The running version and whether a newer one is coming. */
export function UpdateStatus() {
  const [info, setInfo] = useState<UpdateInfo | null>(null);

  useEffect(() => {
    // Keep what is shown when a check fails: the server restarts during updates.
    const check = () => void fetchUpdateInfo().then(setInfo).catch(() => {});
    check();
    const timer = window.setInterval(check, 15_000);
    return () => window.clearInterval(timer);
  }, []);

  if (!info?.version || !info.date) return null;
  const { text, help, color } = describeState(info.state);
  const date = new Date(info.date).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
  const name = info.pull_request ? `Pull request ${info.pull_request}` : `Version ${info.version}`;

  return (
    <Section title="Jarvis version">
      <SettingRow label={`${name}, ${date}`} description={help}>
        <span className="flex items-center gap-2 text-xs whitespace-nowrap" style={{ color }}>
          <span className="w-2 h-2 rounded-full" style={{ background: color }} />
          {text}
        </span>
      </SettingRow>
    </Section>
  );
}
