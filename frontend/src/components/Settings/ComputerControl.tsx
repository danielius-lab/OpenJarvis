import { useState } from 'react';
import { clapHelper } from '../../lib/clap-helper';
import { type ComputerState, findComputer, NEWEST_HELPER, SEEING_HELPER, updateHelper, UPDATING_HELPER, useComputerStore } from '../../lib/computer';
import { Section, SettingRow } from './parts';

const STATES: Record<ComputerState, { label: string; description: string }> = {
  ready: { label: 'Connected', description: 'Jarvis can control this computer. Just ask him.' },
  waiting: {
    label: 'Waiting for your permission',
    description: 'Your browser is asking if this page may connect to apps on this device. Choose Allow.',
  },
  blocked: {
    label: 'Blocked by your browser',
    description: 'Click the icon left of the address, allow "Apps on device", then reload this page.',
  },
  off: {
    label: 'Turned off',
    description: 'Click the blue Jarvis icon next to the clock and tick "Let Jarvis control this computer".',
  },
  missing: {
    label: 'Not connected',
    description: 'Download the clap helper below again and open it. It also controls the computer.',
  },
};

const OLD = {
  label: 'Connected, but there is a newer clap helper',
  description: 'Download the clap helper below again and open it. Then he clicks better, and always uses Google Chrome.',
};
const BLIND = {
  label: 'Connected, but he can\'t see your screen yet',
  description: 'Download the clap helper below again and open it. Then he can see and click too.',
};

/** Whether Jarvis can do things on this computer, and what to do if not. */
export function ComputerControl() {
  const state = useComputerStore((s) => s.state);
  const version = useComputerStore((s) => s.version);
  const shown = state !== 'ready' || version >= NEWEST_HELPER ? STATES[state] : version < SEEING_HELPER ? BLIND : OLD;
  const { label } = shown;
  const [news, setNews] = useState('');
  const old = state === 'ready' && version < NEWEST_HELPER;
  const canUpdate = old && version >= UPDATING_HELPER;
  const description = canUpdate ? 'Press Update, then choose Yes in the small window that opens.' : shown.description;
  const update = async () => {
    setNews('Look for a small window that asks you something.');
    setNews((await updateHelper(clapHelper(window.location.origin))) ?? 'Updating. This takes a few seconds.');
    setTimeout(() => void findComputer(), 8000);
  };
  return (
    <Section title="Computer control">
      <SettingRow label={label} description={description}>
        {canUpdate && (
          <button
            type="button"
            onClick={() => void update()}
            className="px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer whitespace-nowrap"
            style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
          >
            Update
          </button>
        )}
        {state !== 'ready' && (
          <button
            type="button"
            onClick={() => void findComputer()}
            className="px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer whitespace-nowrap"
            style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
          >
            Try again
          </button>
        )}
      </SettingRow>
      {state === 'ready' && (
        <p className="text-xs mt-2" style={{ color: 'var(--color-text-tertiary)' }}>
          {old
            ? `This computer still runs clap helper ${version}. The newest is ${NEWEST_HELPER}, in the file jarvis-clap-${NEWEST_HELPER}.pyw.`
            : `Clap helper ${version}, the newest one.`}
        </p>
      )}
      {news && old && <p role="status" className="text-sm mt-2" style={{ color: 'var(--color-accent)' }}>{news}</p>}
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        Say things like: "open Spotify", "close Discord", "volume to 30", "next song", "search YouTube for music", "type hello", "take a screenshot", "lock my computer". He does nothing while a game is running.
      </p>
      <p className="text-xs mt-2" style={{ color: 'var(--color-text-tertiary)' }}>
        He can also see and click: "what's on my screen?", "click the play button", "write hello to Tom in Discord". Or a whole job at once: "play a Kanye West song", "ask ChatGPT why the sky is blue". A picture of your open window goes to Groq, his online brain, only when you ask about it. When he clicks, Groq gets the words in that window. He asks before he sends, buys or deletes. Move the mouse to stop him.
      </p>
    </Section>
  );
}
