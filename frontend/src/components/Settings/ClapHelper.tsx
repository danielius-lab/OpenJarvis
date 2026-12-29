import { Download } from 'lucide-react';
import { downloadClapInstaller } from '../../lib/clap-helper';
import { Section } from './parts';

const STEPS = [
  'Press Download. If the browser asks, choose Keep.',
  'Open the file. If a blue window says "Windows protected your PC", press More info, then Run anyway.',
  'Wait until it says Done. Now clap twice.',
];

/** Two claps open Jarvis; needs a small program on the user's own computer. */
export function ClapHelper() {
  return (
    <Section title="Clap to open">
      <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
        Clap twice and Jarvis opens on your Windows computer. He turns off by himself while you play Counter-Strike.
      </p>
      <ol className="list-decimal pl-5 my-3 flex flex-col gap-1.5 text-sm" style={{ color: 'var(--color-text)' }}>
        {STEPS.map((step) => <li key={step}>{step}</li>)}
      </ol>
      <button
        type="button"
        onClick={downloadClapInstaller}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium cursor-pointer"
        style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
      >
        <Download size={14} /> Download
      </button>
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        It listens only for claps. No sound is saved or sent. To pause it, add other games or remove it,
        right-click its icon next to the clock.
      </p>
    </Section>
  );
}
