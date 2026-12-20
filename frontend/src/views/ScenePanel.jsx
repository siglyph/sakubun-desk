import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { Busy } from '../components/Japanese.jsx';
import { ScenePicture, SceneBlock } from '../components/SceneView.jsx';
import { EnglishModeControl, useEnglishMode, useExplain } from '../components/Sentence.jsx';

const clock = t => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

/** Scene mode: whole-screen captures for games whose text can be anywhere. */
export default function ScenePanel({ status, onStatus, scenes, live, onLookup, onOpenGrammar }) {
  const [openId, setOpenId] = useState(null);          // the scene being viewed; null: the newest
  const [selectedBlock, setSelectedBlock] = useState(null);
  const [selectedWord, setSelectedWord] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [settings, setSettings] = useState(false);
  const [hotkey, setHotkey] = useState(status.scene.hotkey);
  const [englishMode] = useEnglishMode();
  const scene = scenes.find(s => s.id === openId) || scenes[0];
  const explainer = useExplain(() => (scene ? scene.blocks.filter(b => b.status === 'done').map(b => b.text).join('\n') : ''));

  // A new scene comes in: show it and its first readable box.
  useEffect(() => { setOpenId(null); setSelectedBlock(null); }, [scenes[0]?.id]);
  const block = scene && (scene.blocks.find(b => b.id === selectedBlock) || scene.blocks.find(b => b.status === 'done') || scene.blocks[0]);

  const sc = status.scene;
  const problem = sc.problem;
  const hotkeySource = status.sources.scene;
  const call = async fn => { try { onStatus(await fn()); setMessage(''); } catch (e) { setMessage(e.message); } };
  const capture = async () => {
    setBusy(true); setMessage('');
    try { await api.post('/api/game/scenes', { freeze: false }); } catch (e) { setMessage(e.message); }
    setBusy(false);
  };

  if (problem) {
    return (
      <div className="note">
        <h2>Scene mode isn’t set up</h2>
        <p>It needs the text finder installed on the PC the game runs on: {problem}.</p>
        <p className="muted">Double-click Update Sakubun Desk (or run <code>pip install -r requirements-game.txt</code>), then restart.</p>
      </div>
    );
  }

  return (
    <>
      <div className="readbar">
        <div className="seg" role="group" aria-label="Scene options">
          <button aria-pressed={hotkeySource.on && !hotkeySource.problem} disabled={!!hotkeySource.problem}
            title={hotkeySource.problem ? `Unavailable: ${hotkeySource.problem}` : 'The hotkey works while the game has focus'}
            onClick={() => call(() => api.post('/api/game/sources', { scene: !hotkeySource.on }))}>
            Hotkey{!hotkeySource.problem ? ` (${sc.hotkey})` : ''}</button>
          <button aria-pressed={sc.freeze && !sc.freeze_problem} disabled={!!sc.freeze_problem}
            title={sc.freeze_problem ? `Unavailable: ${sc.freeze_problem}` : 'The hotkey also opens the overlay over the game'}
            onClick={() => call(() => api.post('/api/game/scene-settings', { freeze: !sc.freeze }))}>Overlay</button>
        </div>
        <span className="grow" />
        <button className="btn" onClick={() => setSettings(v => !v)} aria-expanded={settings}>Settings</button>
        <button className="btn primary" onClick={capture} disabled={busy}>Capture scene</button>
      </div>
      {settings && (
        <div className="scene-settings">
          {status.monitors.length > 1 && (
            <label className="row tiny muted">Monitor to capture
              <select value={sc.monitor} onChange={e => call(() => api.post('/api/game/scene-settings', { monitor: Number(e.target.value) }))}>
                <option value={0}>Same as the Visual novel region</option>
                {status.monitors.map(m => <option key={m.id} value={m.id}>{m.id} ({m.width}×{m.height})</option>)}
              </select>
            </label>
          )}
          <div className="row">
            <label className="row tiny muted">Scene hotkey
              <input className="intent" style={{ width: 160 }} type="text" aria-label="Scene hotkey" value={hotkey} onChange={e => setHotkey(e.target.value)} />
            </label>
            <button className="btn" disabled={hotkey.trim() === sc.hotkey}
              onClick={() => call(() => api.post('/api/game/scene-settings', { hotkey }))}>Save hotkey</button>
          </div>
          <div className="row">
            <span className="tiny muted">Behind the overlay</span>
            <div className="seg" role="group" aria-label="Behind the overlay">
              <button aria-pressed={sc.background === 'live'} title="The game keeps running behind the overlay, dimmed"
                onClick={() => call(() => api.post('/api/game/scene-settings', { background: 'live' }))}>Live game</button>
              <button aria-pressed={sc.background === 'snapshot'} title="The screen as it was when you pressed the hotkey. Use this if the live overlay shows a black screen"
                onClick={() => call(() => api.post('/api/game/scene-settings', { background: 'snapshot' }))}>Snapshot</button>
            </div>
            <div className="seg" role="group" aria-label="Card options">
              <button aria-pressed={sc.english} title="Also translate each line on the overlay's card (one Claude request per new line)"
                onClick={() => call(() => api.post('/api/game/scene-settings', { english: !sc.english }))}>English on card</button>
            </div>
          </div>
          <p className="muted tiny">Pressing the scene hotkey in a game captures the screen{sc.freeze && !sc.freeze_problem
            ? ` and opens the overlay over it, like Steam's: every piece of text is outlined, ${sc.background === 'live' ? 'with the game still running behind, dimmed' : 'over the picture of the screen'}. Point at any of it to see what it means, click to keep it open and look words up, press R to look for text again, and Esc or the hotkey to go back to the game`
            : ''}. Every scene also appears here. Run games in borderless windowed mode. If the live overlay shows a black screen instead of your game, choose Snapshot.</p>
        </div>
      )}
      <div className="readbar">
        <span className="muted tiny">{live ? 'Live' : 'Reconnecting…'}{scene ? ` · ${scene.blocks.filter(b => b.status !== 'empty').length} text boxes` : ''}</span>
        <span className="grow" />
        <EnglishModeControl />
      </div>
      {busy && <Busy label="Capturing the screen and finding text…" />}
      {(message || status.notice) && <div className="muted">{message || status.notice}</div>}

      {!scene && <div className="empty">No scenes yet. Press {sc.hotkey} in your game to open the overlay, or tap Capture scene. The whole screen is captured, every piece of text on it is outlined, and you can tap any of it to read it here, on this or any other device.</div>}
      {scene && (
        <div className="scene">
          <ScenePicture scene={scene} selected={block?.id} onSelect={id => setSelectedBlock(id)} />
          <div className="pos">
            {block && <SceneBlock key={`${scene.id}:${block.id}`} scene={scene} block={block} englishMode={englishMode} explainer={explainer}
              selected={selectedWord} onPick={(item, key) => { setSelectedWord(key); onLookup(item); }} onOpenGrammar={onOpenGrammar} />}
            {scene.blocks.every(b => b.status === 'empty') && <div className="muted">No Japanese text was found in this scene.</div>}
          </div>
        </div>
      )}
      {scenes.length > 1 && (
        <div className="history">
          <div className="row"><span className="label">Earlier scenes</span><span className="grow" />
            <button className="link tiny" onClick={() => api.delete('/api/game/scenes').catch(() => {})}>Clear all</button></div>
          <div className="scene-strip">
            {scenes.map(s => (
              <button key={s.id} className={'thumb' + (s.id === scene?.id ? ' on' : '')} onClick={() => { setOpenId(s.id); setSelectedBlock(null); }}>
                <img src={s.image} alt="" /><span className="tiny muted">{clock(s.time)}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </>
  );
}
