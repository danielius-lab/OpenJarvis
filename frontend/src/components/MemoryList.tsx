import { useState, type FormEvent } from 'react';
import { toast } from 'sonner';
import { addToList, KINDS, planYear, type Kind, type Memory } from '../lib/palace';

interface Props {
  kind: Kind;
  memories: Memory[];
  onPick: (id: string) => void;
  onChange: (id: string, values: Partial<Memory>) => Promise<void>;
  onAdded: () => Promise<unknown>;
}

/** Tasks or plans to tick off, by year, with a box to add one by hand. */
export function MemoryList({ kind, memories, onPick, onChange, onAdded }: Props) {
  const now = planYear(new Date());
  const [text, setText] = useState('');
  const [year, setYear] = useState(kind === 'plan' ? now : 0);
  const [busy, setBusy] = useState(false);
  const { one, many } = KINDS.find((k) => k.kind === kind)!;
  // The nearest year first, and what has no year at the end.
  const years = [...new Set(memories.map((m) => m.year))].sort((a, b) => (a || 9999) - (b || 9999));

  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim() || busy) return;
    setBusy(true);
    try {
      if (await addToList(text.trim(), kind, year)) setText('');
      else toast.info('He remembers that already.');
      await onAdded();
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <aside className="mp-card cc-panel" data-kind={kind} aria-label={many}>
      {years.map((y) => {
        const items = memories.filter((m) => m.year === y).sort((a, b) => Number(a.done) - Number(b.done));
        return (
          <section key={y} className="mp-list">
            <h2>{y ? `${many} for ${y}` : years.length > 1 ? 'Any time' : many}
              <span>{items.filter((m) => m.done).length} of {items.length} done</span>
            </h2>
            <ul>
              {items.map((m) => (
                <li key={m.id} data-done={m.done}>
                  <input
                    type="checkbox" checked={m.done} aria-label={`Done: ${m.text}`}
                    onChange={() => void onChange(m.id, { done: !m.done })}
                  />
                  <button type="button" onClick={() => onPick(m.id)}>{m.text}</button>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      <form className="mp-add" onSubmit={add}>
        <label htmlFor="mp-new">New {one.toLowerCase()}</label>
        <input id="mp-new" value={text} maxLength={200} autoComplete="off" onChange={(e) => setText(e.target.value)} />
        <div>
          <select aria-label="Year" value={year} onChange={(e) => setYear(Number(e.target.value))}>
            <option value={0}>Any time</option>
            {[now - 1, now, now + 1].filter((y) => y >= new Date().getFullYear()).map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
          <button type="submit" disabled={!text.trim() || busy}>Add</button>
        </div>
      </form>
    </aside>
  );
}
