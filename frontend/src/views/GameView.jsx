import { useEffect, useState } from 'react';
import { api, store } from '../api.js';
import { Busy } from '../components/Japanese.jsx';
import RegionPicker from '../components/RegionPicker.jsx';
import { applySceneEvent } from '../components/SceneView.jsx';
import ScenePanel from './ScenePanel.jsx';
import { EnglishModeControl, Sentence, useEnglishMode, useExplain } from '../components/Sentence.jsx';

const SOURCES = [['clipboard', 'Clipboard'], ['hotkey', 'Hotkey'], ['watch', 'Auto-watch']];
// Visual novel: text that stays in one dialogue box. Scene: text anywhere on the screen.
const MODES = [['novel', 'Visual novel'], ['scene', 'Scene']];
const SOURCE_LABEL = { clipboard: 'clipboard', hotkey: 'hotkey', watch: 'auto-watch', button: 'capture' };
const clock = t => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

/** One captured line: its sentences, plus fixing an OCR mistake or removing it. */
function Line({ line, englishMode, ai, selected, onPick, onExplain, onStop, onOpenGrammar, onCollapse }) {
  const [draft, setDraft] = useState(null);          // text while editing, else null
  const [error, setError] = useState('');
  const save = async () => {
    try { await api.patch('/api/game/lines/' + line.id, { text: draft }); setDraft(null); setError(''); } catch (e) { setError(e.message); }
  };
  return (
    <div className="gline">
      {draft === null ? line.sentences.map((s, si) => (
        <Sentence key={si + s.text} sentence={s} ai={ai[s.text]} englishMode={englishMode}
          selected={selected?.startsWith(`${line.id}:${si}:`) ? Number(selected.split(':')[2]) : null}
          onPick={(item, i) => onPick(item, `${line.id}:${si}:${i}`)}
          onExplain={guess => onExplain(s, guess)} onStop={() => onStop(s.text)} onOpenGrammar={onOpenGrammar} />
      )) : (
        <div className="sent">
          <textarea className="lineedit" lang="ja" aria-label="Correct the captured text" autoComplete="off" spellCheck={false} rows={2}
            value={draft} onChange={e => setDraft(e.target.value)} />
          <div className="row"><button className="btn primary" onClick={save} disabled={!draft.trim()}>Save</button><button className="btn" onClick={() => setDraft(null)}>Cancel</button>
            {error && <span className="muted">{error}</span>}</div>
        </div>
      )}
      <div className="row tiny muted linemeta">
        <span>{SOURCE_LABEL[line.source] || line.source} · {clock(line.time)}</span><span className="grow" />
        {draft === null && <button className="link" onClick={() => setDraft(line.text)}>Fix text</button>}
        <button className="link" onClick={() => api.delete('/api/game/lines/' + line.id).catch(() => {})}>Remove</button>
        {onCollapse && <button className="link" onClick={onCollapse}>Close</button>}
      </div>
    </div>
  );
}

function SetupNote({ status }) {
  if (!status.enabled) {
    return (
      <div className="note">
        <h2>Play mode is off</h2>
        <p>It takes screenshots of this PC and reads its clipboard, and the app has no login, so it has to be switched on deliberately.</p>
        <ol>
          <li>On the PC the game runs on, install the extra packages: <code>pip install -r requirements-game.txt</code></li>
          <li>Add <code>SAKUBUN_GAME=1</code> to the <code>.env</code> file.</li>
          <li>Restart the server, then come back to this tab.</li>
        </ol>
        <p className="muted">The README has the full steps, including the GPU note for the text reader.</p>
      </div>
    );
  }
  return null;
}

export default function GameView({ onLookup, onOpenGrammar }) {
  const [status, setStatus] = useState(null);
  const [lines, setLines] = useState([]);            // newest first
  const [scenes, setScenes] = useState([]);          // newest first
  const [mode, setMode] = useState(() => store.get('playmode', 'novel'));
  const [live, setLive] = useState(false);
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [opened, setOpened] = useState(() => new Set());   // earlier lines expanded for reading
  const [selected, setSelected] = useState(null);
  const [englishMode] = useEnglishMode();
  const { ai, explain, stop } = useExplain(() => lines.slice(0, 4).reverse().map(l => l.text).join(''));

  useEffect(() => { api.get('/api/game/status').then(setStatus).catch(e => setMessage(e.message)); }, []);
  useEffect(() => { store.set('playmode', mode); }, [mode]);

  // The live feed: every open copy of the app (second monitor, phone) gets each line as it is captured.
  const enabled = !!status?.enabled;
  useEffect(() => {
    if (!enabled) return;
    const load = () => {
      api.get('/api/game/lines').then(r => setLines([...r.lines].reverse())).catch(() => {});
      api.get('/api/game/scenes').then(r => setScenes(r.scenes)).catch(() => {});
    };
    const feed = new EventSource('/api/game/stream');
    feed.onopen = () => { setLive(true); load(); };   // also catches up after a dropped connection
    feed.onerror = () => setLive(false);              // the browser retries by itself
    feed.onmessage = e => {
      const ev = JSON.parse(e.data);
      if (ev.type === 'line') setLines(ls => [ev.line, ...ls.filter(l => l.id !== ev.line.id)]);
      else if (ev.type === 'update') setLines(ls => ls.map(l => (l.id === ev.line.id ? ev.line : l)));
      else if (ev.type === 'delete') setLines(ls => ls.filter(l => l.id !== ev.id));
      else if (ev.type === 'clear') setLines([]);
      else if (ev.type === 'status') setStatus(ev.status);
      else if (ev.type.startsWith('scene')) setScenes(ss => applySceneEvent(ss, ev));
    };
    return () => feed.close();
  }, [enabled]);

  if (!status) return <section className="view" aria-label="Play">{message ? <div className="muted">{message}</div> : <Busy label="Checking play mode…" />}</section>;
  if (!status.enabled) return <section className="view" aria-label="Play"><SetupNote status={status} /></section>;
  if (picking) return <section className="view" aria-label="Play"><RegionPicker status={status} onStatus={setStatus} onClose={() => setPicking(false)} /></section>;

  const toggle = async name => {
    try { setStatus(await api.post('/api/game/sources', { [name]: !status.sources[name].on })); } catch (e) { setMessage(e.message); }
  };
  const capture = async () => {
    setBusy(true); setMessage('');
    try {
      const r = await api.post('/api/game/capture', {});
      if (r.line) setLines(ls => [r.line, ...ls.filter(l => l.id !== r.line.id)]);
      else setMessage(r.notice || 'Nothing new was read.');
    } catch (e) { setMessage(e.message); }
    setBusy(false);
  };
  const pick = (item, key) => { setSelected(key); onLookup(item); };
  const lineProps = { englishMode, ai, selected, onPick: pick, onExplain: explain, onStop: stop, onOpenGrammar };
  const [current, ...earlier] = lines;
  const hasRegion = !!status.presets[status.active];
  const note = message || status.notice || (status.ocr.state === 'loading' ? 'Loading the text reader. The first capture takes a while.' : '');

  const modeBar = (
    <div className="seg modes" role="group" aria-label="Kind of game">
      {MODES.map(([id, label]) => <button key={id} aria-pressed={mode === id} onClick={() => setMode(id)}>{label}</button>)}
    </div>
  );
  if (mode === 'scene') {
    return (
      <section className="view" aria-label="Play">
        {modeBar}
        <ScenePanel status={status} onStatus={setStatus} scenes={scenes} live={live} onLookup={onLookup} onOpenGrammar={onOpenGrammar} />
      </section>
    );
  }

  return (
    <section className="view" aria-label="Play">
      {modeBar}
      <div className="readbar">
        <div className="seg" role="group" aria-label="Where lines come from">
          {SOURCES.map(([name, label]) => {
            const s = status.sources[name];
            return <button key={name} aria-pressed={s.on && !s.problem} disabled={!!s.problem} title={s.problem ? `Unavailable: ${s.problem}` : ''} onClick={() => toggle(name)}>
              {label}{name === 'hotkey' && !s.problem ? ` (${status.hotkey})` : ''}</button>;
          })}
        </div>
        <span className="grow" />
        <button className="btn" onClick={() => setPicking(true)} disabled={!!status.capture_problem}>{hasRegion ? `Region: ${status.active}` : 'Set region'}</button>
        <button className="btn primary" onClick={capture} disabled={busy || !!status.capture_problem || !hasRegion}>Capture</button>
      </div>
      <div className="readbar">
        <span className="muted tiny">{live ? 'Live' : 'Reconnecting…'}{status.capture_problem ? ` · Screen capture is not set up: ${status.capture_problem}.` : !hasRegion ? ' · Set a region to capture from the screen.' : ''}</span>
        <span className="grow" />
        <EnglishModeControl />
      </div>
      {busy && <Busy label="Reading the screen…" />}
      {note && <div className="muted">{note}</div>}

      <div className="pos feed">
        {!current && <div className="empty">No lines yet. Press the hotkey in your game, tap Capture, or copy a line with a text hooker, and it appears here on every device that has this page open.</div>}
        {current && <Line key={current.id} line={current} {...lineProps} />}
        {earlier.length > 0 && (
          <div className="history">
            <div className="row"><span className="label">Earlier</span><span className="grow" />
              <button className="link tiny" onClick={() => api.delete('/api/game/lines').catch(() => {})}>Clear all</button></div>
            {earlier.map(line => opened.has(line.id)
              ? <Line key={line.id} line={line} {...lineProps} onCollapse={() => setOpened(o => { const n = new Set(o); n.delete(line.id); return n; })} />
              : <button key={line.id} className="hline" lang="ja" onClick={() => setOpened(o => new Set(o).add(line.id))}>{line.text}</button>)}
          </div>
        )}
      </div>
    </section>
  );
}
