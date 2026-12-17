import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { Busy } from '../components/Japanese.jsx';
import { ScenePicture, SceneBlock, applySceneEvent } from '../components/SceneView.jsx';
import { useEnglishMode, useExplain } from '../components/Sentence.jsx';
import DictionaryPane from './DictionaryPane.jsx';
import GrammarPane from './GrammarPane.jsx';

const sceneFromHash = () => { const m = window.location.hash.match(/^#freeze-(\d+)/); return m ? Number(m[1]) : null; };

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

/**
 * The frozen frame shown over the game (opened full screen by the freeze-frame window on the gaming PC
 * at #freeze-<scene id>). It looks like the game at the moment the hotkey was pressed, with the text
 * outlined: hover a box to read it, click to keep it open, Esc to go back to the game.
 */
export default function FreezeView() {
  const [sceneId, setSceneId] = useState(sceneFromHash);
  const [scenes, setScenes] = useState([]);
  const [hovered, setHovered] = useState(null);
  const [pinned, setPinned] = useState(null);
  const [lookup, setLookup] = useState(null);        // { word } or { grammar }: the side panel
  const [error, setError] = useState('');
  const [hint, setHint] = useState(true);
  const [englishMode] = useEnglishMode();
  const scene = scenes.find(s => s.id === sceneId);
  const explainer = useExplain(() => (scene ? scene.blocks.filter(b => b.status === 'done').map(b => b.text).join('\n') : ''));
  const state = useRef({});
  state.current = { pinned, lookup };

  useEffect(() => {
    const onHash = () => { setSceneId(sceneFromHash()); setHovered(null); setPinned(null); setLookup(null); setHint(true); };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  useEffect(() => {
    if (!sceneId) return;
    setError('');
    api.get(`/api/game/scenes/${sceneId}`).then(r => setScenes(ss => applySceneEvent(ss, { type: 'scene', scene: r.scene })))
      .catch(e => setError(e.message));
    const t = setTimeout(() => setHint(false), 4000);
    return () => clearTimeout(t);
  }, [sceneId]);
  useEffect(() => {
    const feed = new EventSource('/api/game/stream');
    feed.onmessage = e => setScenes(ss => applySceneEvent(ss, JSON.parse(e.data)));
    return () => feed.close();
  }, []);
  useEffect(() => {
    const onKey = e => {
      if (e.key !== 'Escape') return;
      const { pinned: p, lookup: l } = state.current;
      if (l) setLookup(null);
      else if (p) setPinned(null);
      else api.post('/api/game/freeze/close', {}).catch(() => {});
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  if (error) return <div className="freeze"><div className="fhint">{error} Press Esc to go back to the game.</div></div>;
  if (!scene) return <div className="freeze"><div className="fhint"><Busy label="Loading…" /></div></div>;
  const shownId = pinned ?? hovered;
  const block = scene.blocks.find(b => b.id === shownId);
  // Put the reading beside the box, on whichever side has room, and clear of the look-up panel when it is open.
  const pos = block ? popupPlace(block, lookup ? Math.min(440, window.innerWidth * 0.4) : 0) : null;

  return (
    <div className="freeze" onMouseLeave={() => setHovered(null)}>
      <ScenePicture scene={scene} fill selected={shownId}
        onHover={id => (pinned === null ? setHovered(id) : undefined)} onSelect={id => { setPinned(id); setHovered(id); }} />
      <div className="fclick" onClick={() => setPinned(null)} hidden={pinned === null} />
      {block && (
        <div className={'fpop' + (pinned !== null ? ' pinned' : '')} style={pos} onClick={() => setPinned(block.id)} onMouseEnter={() => setHovered(block.id)}>
          <SceneBlock key={`${scene.id}:${block.id}`} scene={scene} block={block} englishMode={englishMode} explainer={explainer}
            onPick={item => { setPinned(block.id); setLookup({ word: item }); }}
            onOpenGrammar={id => { setPinned(block.id); setLookup({ grammar: { id } }); }} />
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
      {hint && <div className="fhint">Hover any outlined text to read it, click to keep it open. Esc goes back to the game.</div>}
    </div>
  );
}
