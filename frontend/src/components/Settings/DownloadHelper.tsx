import { useState } from 'react';
import { Download } from 'lucide-react';
import { downloadClapHelper } from '../../lib/clap-helper';
import { pageOutdated } from '../../lib/page-update';
import { downloadProblem, fetchUpdateInfo } from '../../lib/update-status';

/** Downloads the clap app, unless that would give an old one. */
export function DownloadHelper() {
  const [problem, setProblem] = useState<string | null>(null);

  // The app comes from this page, so an old page would give an old app.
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
    <>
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
    </>
  );
}
