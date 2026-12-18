import { useState } from 'react';
import { api } from '../api.js';
import { LineFeed } from '../components/GameLine.jsx';
import { EnglishModeControl } from '../components/Sentence.jsx';

/** Overlay mode: point at text in a running game on the gaming PC and see what it means. */
export default function OverlayPanel({ status, onStatus, lines, live, lineProps }) {
  const [settings, setSettings] = useState(false);
  const [hotkey, setHotkey] = useState(status.overlay.hotkey);
  const [message, setMessage] = useState('');
  const ov = status.overlay;
  const hotkeySource = status.sources.overlay;
  const call = async fn => { try { onStatus(await fn()); setMessage(''); } catch (e) { setMessage(e.message); } };

  if (ov.problem) {
    return (
      <div className="note">
        <h2>The overlay isn’t available here</h2>
        <p>It runs on a Windows gaming PC: {ov.problem}.</p>
        <p className="muted">Start Sakubun Desk on the PC the game runs on, with Play mode on (Update Sakubun Desk installs what it needs).
          The lines you point at there still show up here, on any device.</p>
      </div>
    );
  }

  return (
    <>
      <div className="readbar">
        {ov.active && <span className="ostate" role="status">On</span>}
        <button className={'btn' + (ov.active ? '' : ' primary')} onClick={() => call(() => api.post('/api/game/overlay', { on: !ov.active }))}>
          {ov.active ? 'Turn off overlay' : 'Turn on overlay'}</button>
        <div className="seg" role="group" aria-label="Overlay options">
          <button aria-pressed={hotkeySource.on && !hotkeySource.problem} disabled={!!hotkeySource.problem}
            title={hotkeySource.problem ? `Unavailable: ${hotkeySource.problem}` : 'The hotkey works while the game has focus'}
            onClick={() => call(() => api.post('/api/game/sources', { overlay: !hotkeySource.on }))}>
            Hotkey{!hotkeySource.problem ? ` (${ov.hotkey})` : ''}</button>
          <button aria-pressed={ov.english} title="Also translate each line on the card (one Claude request per new line)"
            onClick={() => call(() => api.post('/api/game/overlay-settings', { english: !ov.english }))}>English on card</button>
        </div>
        <span className="grow" />
        <button className="btn" onClick={() => setSettings(v => !v)} aria-expanded={settings}>Settings</button>
      </div>
      {settings && (
        <div className="scene-settings">
          <div className="row">
            <label className="row tiny muted">Overlay hotkey
              <input className="intent" style={{ width: 160 }} type="text" aria-label="Overlay hotkey" value={hotkey}
                spellCheck={false} onChange={e => setHotkey(e.target.value)} />
            </label>
            <button className="btn" disabled={!hotkey.trim() || hotkey === ov.hotkey}
              onClick={() => call(() => api.post('/api/game/overlay-settings', { hotkey }))}>Save</button>
          </div>
        </div>
      )}
      <p className="muted tiny">
        {ov.active ? 'The overlay is on: rest' : `Press ${ov.hotkey} in a game to turn the overlay on, then rest`} the mouse on any Japanese
        text and a card under it shows the furigana, what each word means and the grammar in it. The game keeps every click. Move away
        and the card goes; press {ov.hotkey} {ov.active ? 'to turn the overlay off' : 'again to turn it off'}. Run the game in borderless
        windowed mode, and only use the overlay with games that have no anti-cheat.</p>
      {message && <div className="muted">{message}</div>}
      <div className="readbar">
        <span className="muted tiny">{live ? 'Live' : 'Reconnecting…'} · lines you pointed at</span>
        <span className="grow" />
        <EnglishModeControl />
      </div>
      <LineFeed lines={lines} lineProps={lineProps}
        empty="Nothing yet. Each line you point at with the overlay shows up here too, on every device with this page open."
        onClear={() => api.delete('/api/game/lines?only=overlay').catch(() => {})} />
    </>
  );
}
