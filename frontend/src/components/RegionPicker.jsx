import { useRef, useState } from 'react';
import { api } from '../api.js';

const clamp = v => Math.min(1, Math.max(0, v));

/** Capture setup: draw the region to read on a screenshot of the PC, keep one region per game, set the hotkey. */
export default function RegionPicker({ status, onStatus, onClose }) {
  const active = status.presets[status.active];
  const [monitor, setMonitor] = useState(active?.monitor || 1);
  const [rect, setRect] = useState(active ? { x: active.x, y: active.y, w: active.w, h: active.h } : null);
  const [name, setName] = useState(status.active || '');
  const [stamp, setStamp] = useState(() => Date.now());      // changes to fetch a fresh screenshot
  const [shotFailed, setShotFailed] = useState(false);
  const [hotkey, setHotkey] = useState(status.hotkey);
  const [message, setMessage] = useState('');
  const [test, setTest] = useState(null);              // { busy } or the reader's result for the drawn box
  const start = useRef(null);
  const shot = useRef(null);

  // Positions are kept as fractions of the monitor, so the region survives a resolution change.
  const at = e => {
    const box = shot.current.getBoundingClientRect();
    return [clamp((e.clientX - box.left) / box.width), clamp((e.clientY - box.top) / box.height)];
  };
  const down = e => { e.preventDefault(); shot.current.setPointerCapture(e.pointerId); start.current = at(e); setRect({ x: start.current[0], y: start.current[1], w: 0, h: 0 }); };
  const move = e => {
    if (!start.current) return;
    const [x, y] = at(e), [sx, sy] = start.current;
    setRect({ x: Math.min(x, sx), y: Math.min(y, sy), w: Math.abs(x - sx), h: Math.abs(y - sy) });
  };
  const up = () => { start.current = null; };

  const call = async (fn, ok) => {
    try { onStatus(await fn()); setMessage(ok || ''); } catch (e) { setMessage(e.message); }
  };
  const save = () => call(() => api.put('/api/game/region', { name: name.trim() || 'Default', monitor, ...rect }), 'Region saved.');
  const usable = rect && rect.w > 0.01 && rect.h > 0.01;
  const runTest = async () => {
    setTest({ busy: true });
    try { setTest(await api.post('/api/game/region/test', { name: name.trim() || 'Default', monitor, ...rect })); }
    catch (e) { setTest({ error: e.message }); }
  };

  return (
    <div className="picker">
      <div className="row">
        <h2>Capture setup</h2><span className="grow" />
        <button className="btn" onClick={onClose}>Done</button>
      </div>
      <p className="muted">Drag a box around where the game shows its text (the dialogue or subtitle box), keeping as little of the characters and scenery inside it as you can. Then press Test to check what the reader picks up before saving.</p>

      <div className="row">
        {status.monitors.length > 1 && (
          <label className="row tiny muted">Monitor
            <select value={monitor} onChange={e => { setMonitor(Number(e.target.value)); setShotFailed(false); }}>
              {status.monitors.map(m => <option key={m.id} value={m.id}>{m.id} ({m.width}×{m.height})</option>)}
            </select>
          </label>
        )}
        <button className="link" onClick={() => { setShotFailed(false); setStamp(Date.now()); }}>Take a new screenshot</button>
      </div>

      {shotFailed ? <div className="muted">Couldn’t get a screenshot from the PC. Check that the server is running there and the capture packages are installed.</div> : (
        <div className="shot" ref={shot} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
          <img src={`/api/game/screenshot?monitor=${monitor}&t=${stamp}`} alt="Screenshot of the PC" draggable={false} onError={() => setShotFailed(true)} />
          {rect && <div className="sel-rect" style={{ left: rect.x * 100 + '%', top: rect.y * 100 + '%', width: rect.w * 100 + '%', height: rect.h * 100 + '%' }} />}
        </div>
      )}

      <div className="row">
        <input className="intent" style={{ flex: '1 1 180px', width: 'auto' }} type="text" placeholder="Name this region (the game’s title)" aria-label="Region name"
          maxLength={40} value={name} onChange={e => setName(e.target.value)} />
        <button className="btn" onClick={runTest} disabled={!usable || test?.busy} title="Read the box now without saving it">Test</button>
        <button className="btn primary" onClick={save} disabled={!usable}>Save region</button>
      </div>

      {test && (
        <div className="regiontest">
          {test.busy && <div className="muted">Reading the box… (the first time loads the text reader, which takes a while)</div>}
          {test.error && <div className="muted">{test.error}</div>}
          {test.preview && <>
            <div className="label">What the reader sees</div>
            <img src={test.preview} alt="The part of the box the reader looks at" />
            <div className="label">What it reads</div>
            <div lang="ja" className="jp">{test.text || '(nothing)'}</div>
            {!test.japanese && <div className="muted tiny">No Japanese text found. Make the box tighter around just the text, with as little of the picture around it as possible, then test again.</div>}
          </>}
        </div>
      )}

      {Object.keys(status.presets).length > 0 && (
        <div className="chips"><span className="muted tiny">Saved regions</span>
          {Object.keys(status.presets).map(p => (
            <span key={p} className={'chip preset' + (p === status.active ? ' on' : '')}>
              <button onClick={() => call(() => api.post('/api/game/region/use', { name: p }))}>{p}</button>
              <button aria-label={`Delete ${p}`} onClick={() => call(() => api.post('/api/game/region/delete', { name: p }))}>×</button>
            </span>
          ))}
        </div>
      )}

      <div className="row">
        <label className="row tiny muted">Hotkey
          <input className="intent" style={{ width: 160 }} type="text" aria-label="Capture hotkey" value={hotkey} onChange={e => setHotkey(e.target.value)} />
        </label>
        <button className="btn" onClick={() => call(() => api.post('/api/game/hotkey', { hotkey }), 'Hotkey saved.')} disabled={hotkey.trim() === status.hotkey}>Save hotkey</button>
        <span className="muted tiny">e.g. ctrl+shift+j, alt+f9, f8</span>
      </div>
      {message && <div className="muted">{message}</div>}
    </div>
  );
}
