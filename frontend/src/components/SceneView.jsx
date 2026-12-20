import { useState } from 'react';
import { api } from '../api.js';
import { Busy } from './Japanese.jsx';
import { Sentence } from './Sentence.jsx';

/**
 * A captured screen with every piece of text it found outlined. Tap a box to read it (onHover: pointing at one
 * too). Without `picture`, only the boxes are drawn: the overlay over the running game.
 */
export function ScenePicture({ scene, selected, onSelect, onHover, fill = false, picture = true }) {
  return (
    <div className={'scene-pic' + (fill ? ' fill' : '') + (picture ? '' : ' bare')}>
      {picture && <img src={scene.image} alt="The captured screen" draggable={false} />}
      {scene.blocks.map(b => b.status === 'empty' ? null : (
        <button key={b.id} className={`sbox ${b.status}${selected === b.id ? ' sel' : ''}`}
          style={{ left: b.x * 100 + '%', top: b.y * 100 + '%', width: b.w * 100 + '%', height: b.h * 100 + '%' }}
          aria-label={b.text || 'Text being read'} title={b.status === 'failed' ? 'This box could not be read' : ''}
          onClick={() => onSelect(b.id)} onMouseEnter={onHover ? () => onHover(b.id) : undefined} />
      ))}
    </div>
  );
}

/** One text box from a scene: its reading with the usual tools, and fixing a misread. */
export function SceneBlock({ scene, block, englishMode, explainer, selected, onPick, onOpenGrammar }) {
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState('');
  const { ai, explain, stop } = explainer;
  const save = async () => {
    try { await api.patch(`/api/game/scenes/${scene.id}/blocks/${block.id}`, { text: draft }); setDraft(null); setError(''); }
    catch (e) { setError(e.message); }
  };
  if (block.status === 'reading') return <div className="sblock"><Busy label="Reading this box…" /></div>;
  return (
    <div className="sblock">
      {draft !== null ? (
        <div className="sent">
          <textarea className="lineedit" lang="ja" aria-label="Correct the text" autoComplete="off" spellCheck={false} rows={2}
            value={draft} onChange={e => setDraft(e.target.value)} />
          <div className="row"><button className="btn primary" onClick={save} disabled={!draft.trim()}>Save</button>
            <button className="btn" onClick={() => setDraft(null)}>Cancel</button>{error && <span className="muted">{error}</span>}</div>
        </div>
      ) : block.status === 'failed' ? (
        <div className="muted">This box couldn’t be read{block.error ? ` (${block.error})` : ''}. Type what it says with Fix text.</div>
      ) : block.sentences.map((s, si) => (
        <Sentence key={si + s.text} sentence={s} ai={ai[s.text]} englishMode={englishMode}
          selected={selected?.startsWith(`${scene.id}:${block.id}:${si}:`) ? Number(selected.split(':')[3]) : null}
          onPick={(item, i) => onPick(item, `${scene.id}:${block.id}:${si}:${i}`)}
          onExplain={guess => explain(s, guess)} onStop={() => stop(s.text)} onOpenGrammar={onOpenGrammar} />
      ))}
      {draft === null && (
        <div className="row tiny muted linemeta"><span className="grow" />
          <button className="link" onClick={() => setDraft(block.text)}>Fix text</button></div>
      )}
    </div>
  );
}

/** Apply a live-feed event to a list of scenes (newest first). */
export function applySceneEvent(scenes, ev) {
  if (ev.type === 'scene') return [ev.scene, ...scenes.filter(s => s.id !== ev.scene.id)];
  if (ev.type === 'scene_block') {
    return scenes.map(s => s.id !== ev.scene ? s : { ...s, blocks: s.blocks.map(b => (b.id === ev.block.id ? ev.block : b)) });
  }
  if (ev.type === 'scene_delete') return scenes.filter(s => s.id !== ev.id);
  if (ev.type === 'scene_clear') return [];
  return scenes;
}
