import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react';
import { Download, Maximize, Minus, Plus, Upload, X } from 'lucide-react';
import { toast } from 'sonner';
import { useAppStore } from '../lib/store';
import { MemoryList } from '../components/MemoryList';
import {
  changeMemory, fetchPalace, forgetMemory, KINDS, layout, restoreCopy, type Dot, type Kind, type Memory, type Palace,
} from '../lib/palace';
import '../styles/memory-palace.css';

const ALL = { x: 0, y: 0, zoom: 1 };
/** With more dots than this, their labels show only close up. */
const FEW = 40;

const shorten = (text: string) => (text.length > 20 ? `${text.slice(0, 19)}…` : text);

const asButton = (press: () => void) => ({
  role: 'button',
  tabIndex: 0,
  onClick: press,
  onKeyDown: (e: KeyboardEvent) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    e.preventDefault();
    press();
  },
});

/** Everything Jarvis remembers about the user, as a map they can walk through. */
export function MemoryPage() {
  const [palace, setPalace] = useState<Palace | null>(null);
  const [error, setError] = useState('');
  const [picked, setPicked] = useState<{ topic?: string; id?: string }>({});
  const [shown, setShown] = useState<Kind | null>(null);
  const [asking, setAsking] = useState(false);
  const [view, setView] = useState(ALL);
  const drag = useRef<{ from: Dot; view: Dot; moved: boolean } | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const menuOpen = useAppStore((s) => s.sidebarOpen);

  const load = useCallback(
    (now = false) => fetchPalace(now)
      .then((next) => { setPalace(next); setError(''); return next; })
      .catch((e: Error) => { setError(e.message); return null; }),
    [],
  );

  // Look again soon while he is still reading, so that dots appear by themselves.
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const look = async (now: boolean) => {
      const next = document.hidden ? null : await load(now);
      if (!stopped) timer = setTimeout(() => void look(false), next?.pending && !next.problem ? 3000 : 15_000);
    };
    void look(true);
    return () => { stopped = true; clearTimeout(timer); };
  }, [load]);

  const memories = palace?.memories;
  const map = useMemo(() => layout((memories ?? []).filter((m) => !shown || m.kind === shown)), [memories, shown]);
  const size = map.radius + 90;
  // Keep the big labels readable on a big map.
  const far = Math.min(1.7, Math.max(1, size / 420 / Math.max(1, view.zoom)));
  // A dot can move to another group while it is open.
  const topic = map.topics.find((t) => (picked.id ? t.memories.some((m) => m.id === picked.id) : t.id === picked.topic));
  const memory = topic?.memories.find((m) => m.id === picked.id);
  const list = shown && shown !== 'memory' ? shown : null;
  const labels = (memories?.length ?? 0) <= FEW || view.zoom >= 1.8;
  const pick = (next: { topic?: string; id?: string }) => {
    setAsking(false);
    setPicked(next);
  };

  const zoom = useCallback((by: number) => setView((v) => {
    const next = Math.min(6, Math.max(0.6, v.zoom * by));
    return { x: (v.x * next) / v.zoom, y: (v.y * next) / v.zoom, zoom: next };
  }), []);
  // React listens to the wheel passively, which would also scroll the page.
  useEffect(() => {
    const el = svg.current;
    const wheel = (e: WheelEvent) => { e.preventDefault(); zoom(e.deltaY < 0 ? 1.15 : 1 / 1.15); };
    el?.addEventListener('wheel', wheel, { passive: false });
    return () => el?.removeEventListener('wheel', wheel);
  }, [zoom]);

  const move = (e: PointerEvent) => {
    const start = drag.current;
    if (!start || !e.buttons || !svg.current) return;
    const dx = e.clientX - start.from.x;
    const dy = e.clientY - start.from.y;
    if (!start.moved && Math.hypot(dx, dy) < 6) return;
    start.moved = true;
    const box = svg.current.getBoundingClientRect();
    const unit = (2 * size) / Math.min(box.width, box.height);
    setView((v) => ({ ...v, x: start.view.x + dx * unit, y: start.view.y + dy * unit }));
  };

  const show = (kind: Kind | null) => {
    setShown(kind);
    setPicked({});
    setView(ALL);
  };

  const change = async (id: string, values: Partial<Memory>) => {
    try {
      await changeMemory(id, values);
      if (values.kind && shown) setShown(values.kind);
      await load();
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  const forget = async (id: string) => {
    try {
      await forgetMemory(id);
      setPicked({});
      await load();
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  const saveCopy = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify({ memories }, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `jarvis-memory-${new Date().toLocaleDateString('sv')}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const putBack = async (copy: File | undefined) => {
    if (!copy) return;
    try {
      const added = await restoreCopy(await copy.text());
      toast.success(added ? `He remembers ${added} more.` : 'He knew all of it already.');
      await load();
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  const status = error || (!palace ? 'Opening his memory...'
    : palace.problem && palace.pending ? 'He heard you, but could not save it yet. He will try again by himself.'
    : palace.pending ? 'Saving what you just told him...'
    : `He remembers ${palace.memories.length} ${palace.memories.length === 1 ? 'thing' : 'things'}`);

  return (
    <div className="mp-page">
      <header className="mp-top" style={{ paddingLeft: menuOpen ? 0 : 44 }}>
        <div>
          <h1 className="mp-title">Memory palace</h1>
          <p className="mp-status" role="status">{status}</p>
        </div>
        <div className="mp-tools">
          <button type="button" onClick={saveCopy} disabled={!memories?.length}><Download size={14} />Save a copy</button>
          <button type="button" onClick={() => file.current?.click()} disabled={!palace}><Upload size={14} />Put a copy back</button>
          <input
            ref={file} type="file" accept=".json,application/json" hidden
            onChange={(e) => { void putBack(e.target.files?.[0]); e.target.value = ''; }}
          />
        </div>
      </header>

      <div className="mp-kinds" role="group" aria-label="What to show">
        <button type="button" aria-pressed={!shown} onClick={() => show(null)}>Everything</button>
        {KINDS.map(({ kind, many }) => (
          <button key={kind} type="button" data-kind={kind} aria-pressed={shown === kind} onClick={() => show(kind)}>
            <i aria-hidden="true" />{many} <b>{memories?.filter((m) => m.kind === kind && !m.done).length ?? 0}</b>
          </button>
        ))}
      </div>

      <div className="mp-stage">
        <svg
          ref={svg} className="mp-map" viewBox={`${-size} ${-size} ${2 * size} ${2 * size}`} aria-label="Map of memories"
          onPointerDown={(e) => { drag.current = { from: { x: e.clientX, y: e.clientY }, view, moved: false }; }}
          onPointerMove={move}
          // Letting go of the map on top of a dot does not press the dot.
          onClickCapture={(e) => { if (drag.current?.moved) e.stopPropagation(); drag.current = null; }}
        >
          <g transform={`translate(${view.x} ${view.y}) scale(${view.zoom})`} data-labels={labels} style={{ '--far': far } as CSSProperties}>
            {map.topics.map((t) => (
              <g key={t.id} className="mp-topic" data-kind={t.kind} data-on={t === topic}>
                <line x1={0} y1={0} x2={t.x} y2={t.y} />
                {t.memories.map((m) => (
                  <g key={m.id} className="mp-memory" data-on={m.id === picked.id} data-done={m.done}>
                    <line x1={t.x} y1={t.y} x2={m.x} y2={m.y} />
                    <g {...asButton(() => pick({ id: m.id }))} aria-label={m.text}>
                      <circle className="mp-reach" cx={m.x} cy={m.y} r={20} />
                      <circle className="mp-dot" cx={m.x} cy={m.y} r={7} />
                      <text x={m.x} y={m.y + 22}>{shorten(m.label)}</text>
                    </g>
                  </g>
                ))}
                <g {...asButton(() => pick({ topic: t.id }))} aria-label={`${t.name}, ${t.memories.length}`}>
                  <circle className="mp-hub" cx={t.x} cy={t.y} r={13 + Math.min(9, t.memories.length)} />
                  <text className="mp-hub-count" x={t.x} y={t.y + 4.5}>{t.memories.length}</text>
                  <text className="mp-hub-name" x={t.x} y={t.y + 16 + 14 * far + Math.min(9, t.memories.length)}>{t.name}</text>
                </g>
              </g>
            ))}
            <circle className="mp-halo" r={46} />
            <circle className="mp-you" r={34} />
            <text className="mp-you-name" y={46 + 18 * far}>{palace?.name || 'You'}</text>
          </g>
        </svg>

        {palace && !map.topics.length && !palace.pending && (
          <p className="mp-empty">
            {list
              ? `No ${list}s yet. Tell Jarvis about them, or add one in the list.`
              : 'Nothing here yet. Talk to Jarvis about yourself, and your first dots appear here.'}
          </p>
        )}

        <div className="mp-zoom">
          <button type="button" aria-label="Closer" onClick={() => zoom(1.35)}><Plus size={16} /></button>
          <button type="button" aria-label="Further away" onClick={() => zoom(1 / 1.35)}><Minus size={16} /></button>
          <button type="button" aria-label="Show everything" onClick={() => setView(ALL)}><Maximize size={15} /></button>
        </div>

        {list && palace && !topic && (
          <MemoryList
            key={list} kind={list} memories={palace.memories.filter((m) => m.kind === list)}
            onPick={(id) => setPicked({ id })} onChange={change} onAdded={load}
          />
        )}

        {topic && (
          <aside className="mp-card cc-panel" aria-label={memory ? 'Memory' : topic.name}>
            <button type="button" className="mp-close" aria-label="Close" onClick={() => setPicked({})}><X size={16} /></button>
            <p className="mp-kind">{topic.name}</p>
            {memory ? (
              <>
                <h2 data-done={memory.done}>{memory.text}</h2>
                {memory.quote && <blockquote>“{memory.quote}”</blockquote>}
                <p className="mp-when">
                  {memory.quote ? 'You said this on ' : 'Saved on '}
                  {new Date(memory.created_at * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })}
                </p>
                <div className="mp-ask" role="group" aria-label="What this is">
                  {KINDS.map(({ kind, one }) => (
                    <button
                      key={kind} type="button" data-kind={kind} aria-pressed={memory.kind === kind}
                      onClick={() => { if (memory.kind !== kind) void change(memory.id, { kind }); }}
                    >
                      {one}
                    </button>
                  ))}
                </div>
                {asking ? (
                  <div className="mp-ask">
                    <span>Forget this for good?</span>
                    <button type="button" className="mp-danger" onClick={() => void forget(memory.id)}>Forget it</button>
                    <button type="button" onClick={() => setAsking(false)}>Keep it</button>
                  </div>
                ) : (
                  <div className="mp-ask">
                    {memory.kind !== 'memory' && (
                      <button type="button" onClick={() => void change(memory.id, { done: !memory.done })}>
                        {memory.done ? 'Not done yet' : 'Mark as done'}
                      </button>
                    )}
                    <button type="button" onClick={() => setAsking(true)}>Forget this</button>
                  </div>
                )}
              </>
            ) : (
              <ul>
                {topic.memories.map((m) => (
                  <li key={m.id}><button type="button" onClick={() => setPicked({ id: m.id })}>{m.text}</button></li>
                ))}
              </ul>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}
