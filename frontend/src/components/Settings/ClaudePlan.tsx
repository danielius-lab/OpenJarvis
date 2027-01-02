import { useCallback, useEffect, useState } from 'react';
import { claudeLine, fetchClaude, signOutOfClaude, type ClaudeStatus } from '../../lib/apps-api';
import { Section, SettingRow } from './parts';

const LOGIN = 'bash .devcontainer/claude.sh login';
const USAGE = 'https://claude.ai/settings/usage';

const button = 'px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer whitespace-nowrap';
const plain = { border: '1px solid var(--color-border)', color: 'var(--color-text)' };

const inEdge = () => /\bEdg\//.test(navigator.userAgent);

/** Sign in to Claude for hard questions, and see how much of the plan is used. */
export function ClaudePlan() {
  const [status, setStatus] = useState<ClaudeStatus | null>(null);
  const [failed, setFailed] = useState(false);
  const [copied, setCopied] = useState('');

  const load = useCallback(async () => {
    setStatus(null);
    setFailed(false);
    await fetchClaude().then(setStatus, () => setFailed(true));
  }, []);
  useEffect(() => { void load(); }, [load]);
  const signOut = async () => {
    setStatus(null);
    setFailed(false);
    await signOutOfClaude().then(load, () => setFailed(true));
  };

  const copy = (text: string) => (
    <button type="button" className={button} style={plain} onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(text), () => {})}>
      {copied === text ? 'Copied' : 'Copy'}
    </button>
  );
  const check = (
    <button type="button" className={button} style={plain} onClick={() => void load()}>Check again</button>
  );

  return (
    <Section title="Claude for hard questions and clicking">
      {!status ? (
        <div className="flex items-center justify-between gap-3 text-xs" style={{ color: 'var(--color-text-tertiary)' }}>
          {failed ? <>Jarvis did not answer. {check}</> : 'Checking...'}
        </div>
      ) : status.signed_in ? (
        <>
          <SettingRow label={status.account ? `Signed in to Claude as ${status.account}` : 'You are signed in to Claude'} description={claudeLine(status)}>{check}</SettingRow>
          <div className="flex items-center justify-between gap-3 mt-3 text-sm" style={{ color: 'var(--color-text-secondary)' }}>
            Not your account? Sign out, then sign in with yours.
            <button type="button" className={button} style={plain} onClick={() => void signOut()}>Sign out of Claude</button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm" style={{ color: 'var(--color-text)' }}>
            Jarvis can use the spare part of your Claude plan for hard questions and for clicking on your screen.
            At most {status.daily_limit} questions and {status.daily_steps} clicking steps a day, and he stops when your week is {status.week_limit}% used.
          </p>
          {inEdge() && (
            <p className="text-sm mt-3 flex flex-wrap items-center gap-2" style={{ color: 'var(--color-accent)' }}>
              Jarvis is open in Microsoft Edge now, so links here open in Edge too. To use Google Chrome, copy his address and open it there first.
              {copy(window.location.origin)}
            </p>
          )}
          <ol className="text-sm list-decimal pl-5 my-3 flex flex-col gap-2" style={{ color: 'var(--color-text-secondary)' }}>
            <li>
              Open <a href={USAGE} target="_blank" rel="noreferrer" className="underline" style={{ color: 'var(--color-accent)' }}>your Claude usage page</a>{' '}
              and check that usage credits are off. Then nothing extra can be charged.
            </li>
            <li>
              On GitHub, in your codespace, click in the Terminal, paste this line and press Enter:
              <span className="flex flex-wrap items-center gap-2 mt-1">
                <code className="select-all break-all" style={{ color: 'var(--color-text)' }}>{LOGIN}</code>
                {copy(LOGIN)}
              </span>
            </li>
            <li>
              Copy the link it shows (don't click it) and paste it into Google Chrome. Check that Claude shows your own account there,
              then sign in and copy the code you get into the Terminal.
            </li>
            <li>Come back here and press Check again.</li>
          </ol>
          {check}
          <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
            {status.installed ? '' : 'Claude Code is not installed yet. The line above installs it first. '}
            Claude asks you to sign in again now and then. Until you do, Jarvis uses his free brain.
          </p>
        </>
      )}
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        A hard question goes to Claude with your conversation and the things Jarvis needs to know to answer it.
        When he clicks, the names of the buttons and the texts in the open window go to Claude, never a picture.
        Type the code only in the Terminal, never here or in a chat.
      </p>
    </Section>
  );
}
