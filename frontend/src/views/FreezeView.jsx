import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { Busy } from '../components/Japanese.jsx';
import MeaningCard from '../components/MeaningCard.jsx';
import { ScenePicture, applySceneEvent } from '../components/SceneView.jsx';
import DictionaryPane from './DictionaryPane.jsx';
import GrammarPane from './GrammarPane.jsx';

const sceneFromHash = () => { const m = window.location.hash.match(/^#freeze-(\d+)/); return m ? Number(m[1]) : null; };
const liveFromHash = () => /^#freeze-\d+-live/.test(window.location.hash);

/**
 * Where the reading goes for a box (x, y, w, h as fractions of the screen): beside it where there is room,
 * otherwise above or below it, and never under the look-up panel (side: its width in pixels, 0 when closed).
 */
function popupPlace(b, side) {
  const W = window.innerWidth, H = window.innerHeight, gap = 12;
  const width = Math.min(540, W * 0.44), enough = Math.min(width, 360);
  const roomRight = W - side - (b.x + b.w) * W - 2 * gap, roomLeft = b.x * W - 2 * gap;
  const upper = b.y + b.h / 2 < 0.5;
  if (roomRight >= enough || roomLeft >= enough) {
    const vertical = upper ? { top: b.y * H, maxHeight: Math.min(H * 0.78, H - b.y * H - gap) }
      : { bottom: (1 - b.y - b.h) * H, maxHeight: Math.min(H * 0.78, (b.y + b.h) * H - gap) };
    const horizontal = roomRight >= enough && (roomRight >= roomLeft || roomLeft < enough)
      ? { left: (b.x + b.w) * W + gap, width: Math.min(width, roomRight) }
      : { right: W - b.x * W + gap, width: Math.min(width, roomLeft) };
    return { ...horizontal, ...vertical };
  }
  // A wide box (a dialogue line across the screen): above or below it instead.
  const left = Math.max(gap, Math.min(b.x * W, W - side - width - gap));
  return upper ? { left, width, top: (b.y + b.h) * H + gap, maxHeight: Math.min(H * 0.78, H - (b.y + b.h) * H - 2 * gap) }
    : { left, width, bottom: (1 - b.y) * H + gap, maxHeight: Math.min(H * 0.78, b.y * H - 2 * gap) };
}

const pause = ms => new Promise(r => setTimeout(r, ms));

/**
 * The running game behind the live overlay. The overlay window leaves itself out of screenshots, so fresh
 * screenshots of the monitor show the game underneath; they are drawn here about ten times a second.
 * Calls onUnavailable when this PC can't do it (the snapshot is shown instead).
 */
function LiveGame({ sceneId, onUnavailable }) {
  const canvas = useRef(null);
  useEffect(() => {
    let stop = false;
    const width = Math.min(1920, Math.round(window.innerWidth * (window.devicePixelRatio || 1)));
    (async () => {
      let refused = 0;
      while (!stop) {
        const started = performance.now();
        if (document.hidden) { await pause(300); continue; }
        try {
          const r = await fetch(`/api/game/scenes/${sceneId}/live?w=${width}`, { cache: 'no-store' });
          if (r.status === 410) return;                    // the overlay was closed
          if (r.status === 409) {                          // not (yet) left out of screenshots, or they come out dark
            const code = await r.json().then(j => j.code).catch(() => '');
            if (code === 'live_blocked' || ++refused >= 12) { onUnavailable(); return; }
            await pause(250);
            continue;
          }
          if (!r.ok) throw new Error(String(r.status));
          refused = 0;
          const frame = await createImageBitmap(await r.blob());
          const c = canvas.current;
          if (!c || stop) return;
          if (c.width !== frame.width || c.height !== frame.height) { c.width = frame.width; c.height = frame.height; }
          c.getContext('2d').drawImage(frame, 0, 0);
          frame.close?.();
        } catch {
          await pause(500);
        }
        await pause(Math.max(0, 100 - (performance.now() - started)));
      }
    })();
    return () => { stop = true; };
  }, [sceneId]);
  return <canvas ref={canvas} className="flive" aria-hidden="true" />;
}

/** A box's text corrected by hand (OCR misread it), from the pinned card. */
function FixText({ scene, block, onDone }) {
  const [draft, setDraft] = useState(block.text);
  const [error, setError] = useState('');
  const save = async () => {
    try { await api.patch(`/api/game/scenes/${scene.id}/blocks/${block.id}`, { text: draft }); onDone(); }
    catch (e) { setError(e.message); }
  };
  return (
    <div className="sent">
      <textarea className="lineedit" lang="ja" aria-label="Correct the text" autoComplete="off" spellCheck={false} rows={2} autoFocus
        value={draft} onChange={e => setDraft(e.target.value)} />
      <div className="row"><button className="btn primary" onClick={save} disabled={!draft.trim()}>Save</button>
        <button className="btn" onClick={onDone}>Cancel</button>{error && <span className="muted">{error}</span>}</div>
    </div>
  );
}

/** What the popup says for a box: its meaning, or that it's still being read or couldn't be. */
function BoxReading({ scene, block, english, pinned, onWord, onGrammar }) {
  const [fixing, setFixing] = useState(false);
  useEffect(() => setFixing(false), [block.id, scene.id]);
  if (fixing) return <FixText scene={scene} block={block} onDone={() => setFixing(false)} />;
  if (block.status === 'reading') return <Busy label="Reading this text…" />;
  const fix = pinned && <div className="row tiny muted"><span className="grow" /><button className="link" onClick={() => setFixing(true)}>Fix text</button></div>;
  if (block.status === 'failed') return <div className="muted">This text couldn’t be read{block.error ? ` (${block.error})` : ''}.{fix}</div>;
  return <MeaningCard block={block} english={english} onWord={onWord} onGrammar={onGrammar}>{fix}</MeaningCard>;
}

/**
 * The overlay over the game (opened full screen by the overlay window on the gaming PC at #freeze-<scene id>,
 * or #freeze-<scene id>-live for the see-through kind). Every piece of text found on the screen is outlined,
 * over the running game (dimmed) or over the captured picture: point at a box to see what it means, click it to
 * keep it open and look words up, R to look for text again, Esc to go back to the game.
 */
export default function FreezeView() {
  const [sceneId, setSceneId] = useState(sceneFromHash);
  const [live, setLive] = useState(liveFromHash);
  const [scenes, setScenes] = useState([]);
  const [hovered, setHovered] = useState(null);
  const [pinned, setPinned] = useState(null);
  const [lookup, setLookup] = useState(null);        // { word } or { grammar }: the side panel
  const [english, setEnglish] = useState(false);     // the card's English, as set in Scene settings
  const [error, setError] = useState('');
  const [hint, setHint] = useState(true);
  const [rescanning, setRescanning] = useState(false);
  const [liveFailed, setLiveFailed] = useState(false);   // this PC can't show the live game: show the snapshot
  const scene = scenes.find(s => s.id === sceneId);
  const state = useRef({});
  state.current = { pinned, lookup, rescanning };

  useEffect(() => {
    const onHash = () => { setSceneId(sceneFromHash()); setLive(liveFromHash()); setHovered(null); setPinned(null); setLookup(null); setHint(true); };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  useEffect(() => {
    if (!sceneId) return;
    setError('');
    api.get(`/api/game/scenes/${sceneId}`).then(r => setScenes(ss => applySceneEvent(ss, { type: 'scene', scene: r.scene })))
      .catch(e => setError(e.message));
    const t = setTimeout(() => setHint(false), 5000);
    return () => clearTimeout(t);
  }, [sceneId]);
  useEffect(() => {
    api.get('/api/game/status').then(s => setEnglish(!!s.scene?.english)).catch(() => {});
    const feed = new EventSource('/api/game/stream');
    feed.onmessage = e => {
      const ev = JSON.parse(e.data);
      if (ev.type === 'status') setEnglish(!!ev.status.scene?.english);
      else setScenes(ss => applySceneEvent(ss, ev));
    };
    return () => feed.close();
  }, []);
  useEffect(() => {
    const onKey = e => {
      if (e.target.closest?.('textarea, input')) return;          // typing a correction
      const { pinned: p, lookup: l, rescanning: busy } = state.current;
      if (e.key === 'Escape') {
        if (l) setLookup(null);
        else if (p) setPinned(null);
        else api.post('/api/game/freeze/close', {}).catch(() => {});
      } else if ((e.key === 'r' || e.key === 'R') && !e.ctrlKey && !e.altKey && !e.metaKey && !busy) {
        // The overlay hides for a moment, the screen is captured again and the new scene comes up here.
        setRescanning(true);
        api.post('/api/game/freeze/rescan', {}).catch(err => setError(err.message)).finally(() => setRescanning(false));
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const showLive = live && !liveFailed;
  const cls = 'freeze' + (showLive ? ' live' : '');
  if (error) return <div className={cls}><div className="fhint">{error} Press Esc to go back to the game.</div></div>;
  if (!scene) return <div className={cls}><div className="fhint"><Busy label="Finding text…" /></div></div>;
  const shownId = pinned ?? hovered;
  const block = scene.blocks.find(b => b.id === shownId);
  // Put the reading beside the box, on whichever side has room, and clear of the look-up panel when it is open.
  const pos = block ? popupPlace(block, lookup ? Math.min(440, window.innerWidth * 0.4) : 0) : null;
  const found = scene.blocks.filter(b => b.status !== 'empty').length;

  return (
    <div className={cls} onMouseLeave={() => setHovered(null)}>
      {showLive && <LiveGame sceneId={scene.id} onUnavailable={() => setLiveFailed(true)} />}
      {showLive && <div className="fdim" />}
      <ScenePicture scene={scene} fill picture={!showLive} selected={shownId}
        onHover={id => (pinned === null ? setHovered(id) : undefined)} onSelect={id => { setPinned(id); setHovered(id); }} />
      <div className="fclick" onClick={() => setPinned(null)} hidden={pinned === null} />
      {block && (
        <div className={'fpop' + (pinned !== null ? ' pinned' : '')} style={pos} onClick={() => setPinned(block.id)} onMouseEnter={() => setHovered(block.id)}>
          <BoxReading scene={scene} block={block} english={english} pinned={pinned !== null}
            onWord={item => { setPinned(block.id); setLookup({ word: item }); }}
            onGrammar={id => { setPinned(block.id); setLookup({ grammar: { id } }); }} />
        </div>
      )}
      {lookup && (
        <aside className="fside" aria-label="Look up">
          <div className="drawer-head">
            <span className="reftab" aria-selected="true">{lookup.word ? 'Dictionary' : 'Grammar'}</span>
            <button className="drawer-close" aria-label="Close" onClick={() => setLookup(null)}>✕</button>
          </div>
          {lookup.word ? <DictionaryPane lookup={lookup} onOpenGrammar={id => setLookup({ grammar: { id } })} /> : <GrammarPane openRequest={lookup.grammar} />}
        </aside>
      )}
      {rescanning ? <div className="fhint"><Busy label="Looking for text again…" /></div>
        : (hint || found === 0) && <div className="fhint">
          {found === 0 ? 'No Japanese text found on the screen. ' : 'Point at any outlined text to see what it means; click to keep it open. '}
          R looks again · Esc goes back to the game</div>}
      {live && liveFailed && <div className="fhint ftop">This PC can’t show the live game behind the overlay, so this is the picture from when you pressed the hotkey.</div>}
    </div>
  );
}
