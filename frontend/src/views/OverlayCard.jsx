import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { JpItems, Ruby } from '../components/Japanese.jsx';

const translations = new Map();                       // line -> { status, text }, kept while the card window is open

/**
 * The live overlay's card (opened by the overlay window on the gaming PC at #overlay). The server pushes
 * each card with window.sakubunOverlay(card); the card is drawn, measured and its size handed back
 * through pywebview's bridge, so the window can be fitted around it and put under the text.
 * Read-only on purpose: the card must never take the keyboard from the game.
 */
export default function OverlayCard() {
  const [card, setCard] = useState(null);
  const [english, setEnglish] = useState(null);
  const box = useRef(null);

  useEffect(() => {
    window.sakubunOverlay = c => { setCard(c); return true; };
    api.get('/api/game/overlay/card').then(r => r.card && setCard(c => c || r.card)).catch(() => {});
    document.documentElement.classList.add('overlay-page');
    return () => { delete window.sakubunOverlay; };
  }, []);

  // English, when it's switched on: asked once per line, and remembered.
  useEffect(() => {
    if (!card?.english) { setEnglish(null); return; }
    const key = card.text;
    if (translations.get(key)?.status === 'done') { setEnglish(translations.get(key)); return; }
    setEnglish({ status: 'loading' });
    let live = true;
    api.post('/api/ai/translate', { text: key })
      .then(r => { const v = { status: 'done', text: r.translation }; translations.set(key, v); if (live) setEnglish(v); })
      .catch(e => live && setEnglish({ status: 'error', text: e.message }));
    return () => { live = false; };
  }, [card?.seq, card?.text, card?.english]);

  // Tell the window how big the card is (in screen pixels) whenever it changes.
  useLayoutEffect(() => {
    if (!card || !box.current) return;
    const r = box.current.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const send = () => window.pywebview?.api?.fit(card.seq, Math.ceil(r.width * dpr), Math.ceil(r.height * dpr));
    if (window.pywebview?.api?.fit) send();
    else window.addEventListener('pywebviewready', send, { once: true });
  }, [card, english]);

  if (!card) return null;
  const patterns = card.sentences.flatMap(s => s.detected);
  return (
    <div className="ocard-scroll">
      <div className="ocard" ref={box}>
        <div className="oline" lang="ja">{card.sentences.map((s, i) => <span key={i}><JpItems items={s.items} /></span>)}</div>
        {english && <div className={'oen' + (english.status === 'error' ? ' muted' : '')}>{english.status === 'loading' ? 'Translating…' : english.text}</div>}
        {card.words.length > 0 && (
          <ul className="owords">
            {card.words.map(w => (
              <li key={w.base}>
                <span className="ow" lang="ja"><Ruby parts={w.head} word={w.base} /></span>
                <span className="og">{w.gloss}{w.steps.length > 0 && <span className="osteps"> · {w.steps.join(', ')}</span>}</span>
              </li>
            ))}
          </ul>
        )}
        {patterns.length > 0 && (
          <div className="opats">{patterns.map(p => <span key={p.id} className="opat" lang="ja">{p.short} <small>{p.meaning}</small></span>)}</div>
        )}
      </div>
    </div>
  );
}
