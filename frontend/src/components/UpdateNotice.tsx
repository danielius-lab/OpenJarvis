import { RefreshCw } from 'lucide-react';
import { usePageUpdateStore } from '../lib/page-update';

/** Says on every page that a newer Jarvis is being installed or is ready. */
export function UpdateNotice() {
  const { ready, installing } = usePageUpdateStore();
  if (!ready && !installing) return null;
  return (
    <div
      role="status"
      className="fixed top-3 left-1/2 -translate-x-1/2 z-50 flex items-center gap-3 px-4 py-2 rounded-full text-sm whitespace-nowrap"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-accent)', color: 'var(--color-text)' }}
    >
      {ready ? 'A new version of Jarvis is ready.' : 'Jarvis is installing a new version…'}
      {ready && (
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="flex items-center gap-1.5 font-medium cursor-pointer"
          style={{ color: 'var(--color-accent)' }}
        >
          <RefreshCw size={14} /> Refresh
        </button>
      )}
    </div>
  );
}
