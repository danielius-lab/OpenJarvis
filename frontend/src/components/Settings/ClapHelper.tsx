import { Download } from 'lucide-react';
import { downloadClapHelper, PYTHON_STORE_URL } from '../../lib/clap-helper';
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
        onClick={downloadClapHelper}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer"
        style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
      >
        <Download size={14} /> Download
      </button>
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        It listens only for claps. No sound is saved or sent. You can close its window: it keeps listening, and starts by itself when you turn on your computer. To pause it or turn it off, click its blue icon next to the clock (it can hide behind the small arrow there).
      </p>
    </Section>
  );
}
