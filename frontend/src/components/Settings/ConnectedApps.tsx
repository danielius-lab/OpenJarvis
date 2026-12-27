import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Bell, CalendarDays, CloudSun, KeyRound, Mail, type LucideIcon } from 'lucide-react';
import {
  connectApp,
  disconnectApp,
  fetchApps,
  googleSignInUrl,
  tryApp,
  type AppId,
  type AppsStatus,
  type AppStatus,
} from '../../lib/apps-api';
import { Section, SettingRow } from './parts';

interface Field {
  name: string;
  label: string;
  secret?: boolean;
}

interface AppCard {
  id: AppId;
  name: string;
  icon: LucideIcon;
  about: string;
  example: string;
  fields: Field[];
}

const CARDS: AppCard[] = [
  {
    id: 'calendar',
    name: 'Google Calendar',
    icon: CalendarDays,
    about: 'Copy one link and paste it here.',
    example: "What's on my calendar tomorrow?",
    fields: [{ name: 'link', label: 'Paste the link here' }],
  },
  {
    id: 'gmail',
    name: 'Gmail',
    icon: Mail,
    about: 'Copy one password and paste it here.',
    example: 'Do I have new emails?',
    fields: [
      { name: 'email', label: 'Your Gmail address' },
      { name: 'password', label: 'Paste the 16 letters here', secret: true },
    ],
  },
  {
    id: 'weather',
    name: 'Weather',
    icon: CloudSun,
    about: 'Only needs your city.',
    example: 'Do I need an umbrella today?',
    fields: [{ name: 'location', label: 'Your city' }],
  },
  {
    id: 'github',
    name: 'GitHub notifications',
    icon: Bell,
    about: 'What is new on your GitHub.',
    example: 'Anything new on GitHub?',
    fields: [{ name: 'token', label: 'Paste the token here', secret: true }],
  },
];

// Only for people who already made their own Google project.
const GOOGLE_SIGN_IN: AppCard = {
  id: 'google',
  name: 'Google sign-in',
  icon: KeyRound,
  about: 'You already set this up. You do not need it if you use the boxes above.',
  example: "What's on my calendar tomorrow?",
  fields: [],
};

function Link({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="underline" style={{ color: 'var(--color-accent)' }}>
      {children}
    </a>
  );
}

function Steps({ id }: { id: AppId }) {
  let steps: ReactNode[] = [];
  if (id === 'calendar') {
    steps = [
      <>On a computer, open <Link href="https://calendar.google.com/calendar/r/settings">Google Calendar settings</Link>.</>,
      <>On the left, under <b>Settings for my calendars</b>, click your name. Then click <b>Integrate calendar</b>.</>,
      <>Next to <b>Secret address in iCal format</b>, press the copy button. Paste it below.</>,
    ];
  } else if (id === 'gmail') {
    steps = [
      <>Open <Link href="https://myaccount.google.com/apppasswords">Google app passwords</Link>. Type Jarvis and press <b>Create</b>.</>,
      <>Google shows 16 letters. Paste them below. Your normal password does not work here.</>,
    ];
  } else if (id === 'github') {
    steps = [
      <>Open <Link href="https://github.com/settings/tokens/new?scopes=notifications&description=Jarvis">New GitHub token</Link> and press <b>Generate token</b> at the bottom.</>,
      <>Copy it and paste it below.</>,
    ];
  }
  if (!steps.length) return null;
  return (
    <div className="text-xs mb-3" style={{ color: 'var(--color-text-secondary)' }}>
      <ol className="list-decimal pl-5 flex flex-col gap-2">
        {steps.map((step, i) => <li key={i}>{step}</li>)}
      </ol>
      {id === 'gmail' && (
        <p className="mt-2">
          Does Google say this is not available? First turn on{' '}
          <Link href="https://myaccount.google.com/signinoptions/twosv">2-Step Verification</Link>, then try step 1 again.
        </p>
      )}
      {id === 'calendar' && (
        <p className="mt-2">Anyone with this link can read your calendar, so do not send it to anybody.</p>
      )}
    </div>
  );
}

const button = 'px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer disabled:opacity-50 whitespace-nowrap';
const plain = { background: 'var(--color-bg-secondary)', color: 'var(--color-text)', border: '1px solid var(--color-border)' };
const strong = { background: 'var(--color-accent)', color: 'var(--color-on-accent)', border: '1px solid var(--color-accent)' };

const message = (e: unknown) => (e instanceof Error ? e.message : 'This did not work. Try again.');

function AppRow({ card, app, reload }: { card: AppCard; app: AppStatus; reload: () => Promise<AppsStatus | null> }) {
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState<{ text: string; good: boolean } | null>(null);
  const waiting = useRef<ReturnType<typeof setInterval> | undefined>(undefined);
  useEffect(() => () => clearInterval(waiting.current), []);

  const check = async () => {
    setBusy('Checking...');
    try {
      const problem = await tryApp(card.id);
      setNote(problem ? { text: problem, good: false } : { text: `It works. Ask: "${card.example}"`, good: true });
    } catch (e) {
      setNote({ text: message(e), good: false });
    }
    setBusy('');
  };

  const save = async () => {
    setBusy('Checking...');
    setNote(null);
    try {
      await connectApp(card.id, values);
      setValues({});
      setOpen(false);
      await reload();
      await check();
    } catch (e) {
      setNote({ text: message(e), good: false });
    }
    setBusy('');
  };

  const signIn = async () => {
    // Opened before the request, or the browser blocks it as a pop-up.
    const popup = window.open('', '_blank', 'width=600,height=720');
    setNote(null);
    try {
      const url = await googleSignInUrl();
      if (!popup) throw new Error('Your browser blocked the Google window. Allow pop-ups for this page.');
      popup.opener = null;
      popup.location.href = url;
    } catch (e) {
      popup?.close();
      setNote({ text: message(e), good: false });
      return;
    }
    setNote({
      text: 'Finish in the Google window. If it says the app is not verified, press Advanced, then Go to Jarvis: the app is your own.',
      good: true,
    });
    const until = Date.now() + 15 * 60_000;
    clearInterval(waiting.current);
    waiting.current = setInterval(async () => {
      if (Date.now() > until) clearInterval(waiting.current);
      const now = await reload();
      if (now?.apps.find((a) => a.id === 'google')?.connected) {
        clearInterval(waiting.current);
        await check();
      }
    }, 2500);
  };

  const disconnect = async () => {
    setBusy('Disconnecting...');
    setNote(null);
    try {
      await disconnectApp(card.id);
      await reload();
    } catch (e) {
      setNote({ text: message(e), good: false });
    }
    setBusy('');
  };

  const complete = card.fields.every((f) => values[f.name]?.trim());

  return (
    <div className="py-3" style={{ borderBottom: '1px solid var(--color-border-subtle)' }} data-app={card.id}>
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-3 min-w-0">
          <card.icon size={18} style={{ color: app.connected ? 'var(--color-success)' : 'var(--color-text-tertiary)' }} />
          <div className="min-w-0">
            <div className="text-sm" style={{ color: 'var(--color-text)' }}>{card.name}</div>
            <div className="text-xs mt-0.5" style={{ color: app.connected ? 'var(--color-success)' : 'var(--color-text-tertiary)' }}>
              {app.connected ? 'Connected' : card.about}
            </div>
          </div>
        </div>
        <div className="flex gap-2 flex-wrap">
          {app.connected ? (
            <>
              <button type="button" className={button} style={plain} disabled={!!busy} onClick={() => void check()}>Test</button>
              <button type="button" className={button} style={plain} disabled={!!busy} onClick={() => void disconnect()}>Disconnect</button>
            </>
          ) : (
            <>
              {card.id === 'google' ? (
                <>
                  <button type="button" className={button} style={strong} onClick={() => void signIn()}>Sign in</button>
                  <button type="button" className={button} style={plain} disabled={!!busy} onClick={() => void disconnect()}>Remove</button>
                </>
              ) : (
                <button type="button" className={button} style={open ? plain : strong} aria-expanded={open} onClick={() => setOpen(!open)}>
                  {open ? 'Close' : 'Connect'}
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {open && !app.connected && (
        <form
          className="mt-3 p-3 rounded-lg"
          style={{ background: 'var(--color-bg-secondary)' }}
          autoComplete="off"
          onSubmit={(e) => { e.preventDefault(); if (complete && !busy) void save(); }}
        >
          <Steps id={card.id} />
          <div className="flex flex-col gap-2">
            {card.fields.map((f) => (
              <label key={f.name} className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                {f.label}
                <input
                  type={f.secret ? 'password' : 'text'}
                  name={`jarvis-${card.id}-${f.name}`}
                  autoComplete={f.secret ? 'new-password' : 'off'}
                  value={values[f.name] ?? ''}
                  onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}
                  className="block w-full mt-1 text-sm px-3 py-1.5 rounded-lg outline-none"
                  style={{ background: 'var(--color-bg)', color: 'var(--color-text)', border: '1px solid var(--color-border)' }}
                />
              </label>
            ))}
            <button type="submit" className={`${button} self-start mt-1`} style={strong} disabled={!complete || !!busy}>
              Save
            </button>
          </div>
        </form>
      )}

      {(busy || note) && (
        <div
          role="status"
          className="text-xs mt-2"
          style={{ color: busy ? 'var(--color-text-tertiary)' : note?.good ? 'var(--color-success)' : 'var(--color-error)' }}
        >
          {busy || note?.text}
        </div>
      )}
    </div>
  );
}

export function ConnectedApps() {
  const [status, setStatus] = useState<AppsStatus | null>(null);
  const [error, setError] = useState('');

  const reload = useCallback(async () => {
    try {
      const next = await fetchApps();
      setStatus(next);
      setError('');
      return next;
    } catch (e) {
      setError(message(e));
      return null;
    }
  }, []);
  useEffect(() => { void reload(); }, [reload]);

  return (
    <Section title="Connected apps">
      <p className="text-xs mb-1" style={{ color: 'var(--color-text-tertiary)' }}>
        Connect only what you want. Jarvis can read these apps, not change them. With the online brain on, the emails or
        events needed for an answer are sent to Groq.
      </p>
      {!status && !error && <div className="text-xs py-3" style={{ color: 'var(--color-text-tertiary)' }}>Checking...</div>}
      {error && !status && (
        <div className="text-xs py-3" style={{ color: 'var(--color-error)' }}>
          {error}{' '}
          <button type="button" className="underline cursor-pointer" onClick={() => void reload()}>Try again</button>
        </div>
      )}
      {status && [...CARDS, GOOGLE_SIGN_IN].map((card) => {
        const app = status.apps.find((a) => a.id === card.id);
        if (card.id === 'google' && !app?.ready) return null;
        return app && <AppRow key={card.id} card={card} app={app} reload={reload} />;
      })}
    </Section>
  );
}

export function GroqRow() {
  const [on, setOn] = useState<boolean | null>(null);
  useEffect(() => {
    fetchApps().then((s) => setOn(s.groq), () => {});
  }, []);
  return (
    <SettingRow
      label="Groq"
      description={
        on === false
          ? 'Not set, so Jarvis is slow. Add a Codespaces secret called GROQ_API_KEY on GitHub, then restart the codespace.'
          : 'The fast online brain and hearing. It is kept on GitHub as a Codespaces secret, not here.'
      }
    >
      <span className="text-xs whitespace-nowrap" style={{ color: on ? 'var(--color-success)' : 'var(--color-text-tertiary)' }}>
        {on === null ? 'Checking...' : on ? 'Set' : 'Not set'}
      </span>
    </SettingRow>
  );
}
