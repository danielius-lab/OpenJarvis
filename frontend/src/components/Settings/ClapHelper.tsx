import { useState } from 'react';
import { Download } from 'lucide-react';
import { downloadClapHelper, PYTHON_STORE_URL } from '../../lib/clap-helper';
import { pageOutdated } from '../../lib/page-update';
import { downloadProblem, fetchUpdateInfo } from '../../lib/update-status';
import { Section } from './parts';

const STEPS = [
  <>
    Install the free{' '}
    <a href={PYTHON_STORE_URL} target="_blank" rel="noopener noreferrer" className="underline" style={{ color: 'var(--color-accent)' }}>
      Python install manager
    </a>{' '}
    from the Microsoft Store. It runs the helper.
  </>,
  'Press Download below. If the browser asks, choose Keep.',
  'Open the file. The first time can take a few minutes. If Windows asks which app to use, choose Python.',
  'When a small Jarvis window appears, clap twice.',
];

/** Two claps open Jarvis; needs a small program on the user's own computer. */
export function ClapHelper() {
  const [problem, setProblem] = useState<string | null>(null);

  // The helper comes from this page, so an old page would give an old helper.
  const download = async () => {
    let found: string | null;
    try {
      found = (await pageOutdated())
        ? 'A newer version is ready. Press Ctrl+Shift+R, then Download again.'
        : downloadProblem(await fetchUpdateInfo());
    } catch {
      found = 'Jarvis does not answer right now. He may be restarting, so try again in a minute.';
    }
    setProblem(found);
    if (!found) downloadClapHelper();
  };

  return (
    <Section title="Clap to open">
      <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
        Clap twice and Jarvis opens on your Windows computer. He turns off by himself while you play Counter-Strike.
      </p>
      <ol className="list-decimal pl-5 my-3 flex flex-col gap-1.5 text-sm" style={{ color: 'var(--color-text)' }}>
        {STEPS.map((step, i) => <li key={i}>{step}</li>)}
      </ol>
      <button
        type="button"
        onClick={() => void download()}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer"
        style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
      >
        <Download size={14} /> Download
      </button>
      {problem && (
        <p role="alert" className="text-sm mt-3" style={{ color: 'var(--color-accent)' }}>{problem}</p>
      )}
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        It listens only for claps. No sound is saved or sent. You can close its window: it keeps listening, and starts by itself when you turn on your computer. To pause it or turn it off, click its blue icon next to the clock (it can hide behind the small arrow there).
      </p>
    </Section>
  );
}
