import { useState } from 'react';
import { api } from '../api.js';
import { Sentence } from './Sentence.jsx';

const SOURCE_LABEL = { clipboard: 'clipboard', hotkey: 'hotkey', watch: 'auto-watch', button: 'capture', overlay: 'pointed at' };
const clock = t => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

/** One captured line: its sentences, plus fixing an OCR mistake or removing it. */
export function Line({ line, englishMode, ai, selected, onPick, onExplain, onStop, onOpenGrammar, onCollapse }) {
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

/** The newest line in full, and the earlier ones as one-line buttons that open them. */
export function LineFeed({ lines, lineProps, empty, onClear }) {
  const [opened, setOpened] = useState(() => new Set());   // earlier lines expanded for reading
  const [current, ...earlier] = lines;
  const close = id => setOpened(o => { const n = new Set(o); n.delete(id); return n; });
  return (
    <div className="pos feed">
      {!current && <div className="empty">{empty}</div>}
      {current && <Line key={current.id} line={current} {...lineProps} />}
      {earlier.length > 0 && (
        <div className="history">
          <div className="row"><span className="label">Earlier</span><span className="grow" />
            <button className="link tiny" onClick={onClear}>Clear all</button></div>
          {earlier.map(line => opened.has(line.id)
            ? <Line key={line.id} line={line} {...lineProps} onCollapse={() => close(line.id)} />
            : <button key={line.id} className="hline" lang="ja" onClick={() => setOpened(o => new Set(o).add(line.id))}>{line.text}</button>)}
        </div>
      )}
    </div>
  );
}
