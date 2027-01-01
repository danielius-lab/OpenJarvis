import { codePicture, isPhone } from '../../lib/phone';
import { codespacePage } from '../../lib/power';
import { Section } from './parts';

const STEPS = [
  'Open the Camera on your iPhone and point it at this code. Tap the link.',
  'Sign in to GitHub with your own account. Jarvis opens.',
  'Tap Share, then "Add to Home Screen". Turn off "Open as Web App" and tap Add.',
];

/** Get Jarvis onto the user's phone without typing his long address. */
export function PhoneSettings() {
  if (!codespacePage(window.location?.hostname ?? '') || isPhone(navigator.userAgent)) return null;
  return (
    <Section title="Jarvis on your iPhone">
      <div className="flex flex-wrap items-center gap-5">
        <img
          src={codePicture(window.location.origin)}
          alt="Code with the address of your Jarvis"
          width={168}
          height={168}
          className="rounded-lg shrink-0"
          style={{ background: '#fff' }}
        />
        <ol className="list-decimal pl-5 flex flex-col gap-1.5 text-sm flex-1 min-w-52" style={{ color: 'var(--color-text)' }}>
          {STEPS.map((step) => <li key={step}>{step}</li>)}
        </ol>
      </div>
      <p className="text-xs mt-3" style={{ color: 'var(--color-text-tertiary)' }}>
        Only you can open him: GitHub asks for your account. If he is off, the page on your phone has a Start button.
      </p>
    </Section>
  );
}
