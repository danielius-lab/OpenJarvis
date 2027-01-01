import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import {
  cancelReminder, connectPhone, disconnectPhone, fetchReminders, whenLabel, type RemindersInfo,
} from '../../lib/reminders';
import { Section, SettingRow } from './parts';

const APP = 'https://apps.apple.com/app/ntfy/id1625396347';

const button = 'px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer whitespace-nowrap disabled:opacity-60';
const strong = { background: 'var(--color-accent)', color: 'var(--color-on-accent)' };
const plain = { border: '1px solid var(--color-border)', color: 'var(--color-text)' };

/** Connect the phone that shows reminders, and see what is still to come. */
export function Reminders() {
  const [info, setInfo] = useState<RemindersInfo | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => fetchReminders().then(setInfo, () => {}), []);
  useEffect(() => { void load(); }, [load]);

  const run = async (work: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await work();
      if (done) toast.success(done);
    } catch (e) {
      toast.error((e as Error).message);
    }
    await load();
    setBusy(false);
  };
  const test = () => run(connectPhone, 'Sent. Look at your phone and your watch.');

  return (
    <Section title="Reminders">
      {!info ? (
        <p className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>One moment...</p>
      ) : info.on ? (
        <>
          <SettingRow label="Your phone is connected" description='Say "remind me at 6 to call mum". It arrives even when Jarvis is off.'>
            <div className="flex flex-wrap justify-end gap-2">
              <button type="button" className={button} style={plain} disabled={busy} onClick={() => void test()}>Send a test</button>
              <button type="button" className={button} style={plain} disabled={busy} onClick={() => void run(disconnectPhone, 'Reminders are off.')}>Turn off</button>
            </div>
          </SettingRow>
          {info.reminders.map((r) => (
            <SettingRow
              key={r.id} label={r.text}
              description={whenLabel(r.at, new Date()) + (r.sent ? '' : '. Not on your phone yet: Jarvis must be on in the 3 days before.')}
            >
              <button type="button" className={button} style={plain} disabled={busy} aria-label={`Cancel: ${r.text}`} onClick={() => void run(() => cancelReminder(r.id))}>
                Cancel
              </button>
            </SettingRow>
          ))}
          <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
            {info.reminders.length === 0 && 'No reminders set. '}Your code in the ntfy app is <b>{info.code}</b>. Nothing arrived? Check that it is the same there.
          </p>
        </>
      ) : (
        <>
          <p className="text-sm" style={{ color: 'var(--color-text)' }}>Get reminders on your iPhone and Garmin watch, even when Jarvis is off.</p>
          <ol className="text-sm list-decimal pl-5 mt-3 flex flex-col gap-2" style={{ color: 'var(--color-text-secondary)' }}>
            <li>On your iPhone, get the free app <a href={APP} target="_blank" rel="noreferrer" className="underline" style={{ color: 'var(--color-accent)' }}>ntfy</a> from the App Store. Open it and allow notifications.</li>
            <li>
              In the app, press + and type this code:
              <code className="block mt-1 text-lg select-all break-all" style={{ color: 'var(--color-text)' }}>{info.code}</code>
            </li>
            <li>On the watch, hold UP, then choose Connectivity, Phone, Notifications, and turn them on.</li>
            <li>Lock your iPhone, then press this button.</li>
          </ol>
          <button type="button" className={`${button} mt-4`} style={strong} disabled={busy} onClick={() => void test()}>Send a test</button>
          <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
            Your reminders go through ntfy.sh, a free service. Anyone who has your code can read them, so keep it to yourself.
          </p>
        </>
      )}
    </Section>
  );
}
