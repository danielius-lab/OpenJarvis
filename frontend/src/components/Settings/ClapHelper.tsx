import { hasClapped, PYTHON_STORE_URL } from '../../lib/clap-helper';
import { useComputerStore } from '../../lib/computer';
import { DownloadHelper } from './DownloadHelper';
import { Section, SettingRow, Steps } from './parts';

const STEPS = [
  <>
    Install the free{' '}
    <a href={PYTHON_STORE_URL} target="_blank" rel="noopener noreferrer" className="underline" style={{ color: 'var(--color-accent)' }}>
      Python install manager
    </a>{' '}
    from the Microsoft Store. It runs the clap app.
  </>,
  'Press Download below. If the browser asks, choose Keep.',
  'Open the file. The first time can take a few minutes. If Windows asks which app to use, choose Python.',
  'When a small Jarvis window appears, clap twice.',
];

/** Two claps open Jarvis; needs a small program on the user's own computer. */
export function ClapHelper() {
  const state = useComputerStore((s) => s.state);
  const running = state === 'ready' || state === 'off';
  // An older clap app cannot be seen from here, but its claps do arrive.
  const status = running
    ? { label: 'Clap app connected', description: 'Clap twice and Jarvis opens.' }
    : hasClapped()
      ? { label: 'Clapping works', description: 'Your claps have opened Jarvis in this browser.' }
      : { label: 'Clap twice to open Jarvis', description: 'This needs the clap app on your Windows computer.' };

  return (
    <Section title="Clap to open">
      <SettingRow {...status}>{null}</SettingRow>
      <details className="mt-3 text-sm" style={{ color: 'var(--color-text)' }}>
        <summary className="cursor-pointer" style={{ color: 'var(--color-text-secondary)' }}>
          Install it on a new computer
        </summary>
        <Steps steps={STEPS} />
        <DownloadHelper />
      </details>
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        It listens only for claps, and no sound is saved or sent. It starts with your computer and turns off while you play Counter-Strike. To pause it, click the blue Jarvis icon next to the clock (it can hide behind the small arrow there).
      </p>
    </Section>
  );
}
