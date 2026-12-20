import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { JpItems, Ruby } from './Japanese.jsx';

const translations = new Map();                       // line -> { status, text }, kept while the page is open

/** A line's English (one AI request per line, remembered), for cards with English switched on. */
function useTranslation(text, on) {
  const [english, setEnglish] = useState(null);
  useEffect(() => {
    if (!on || !text) { setEnglish(null); return; }
    if (translations.get(text)?.status === 'done') { setEnglish(translations.get(text)); return; }
    setEnglish({ status: 'loading' });
    let live = true;
    api.post('/api/ai/translate', { text })
      .then(r => { const v = { status: 'done', text: r.translation }; translations.set(text, v); if (live) setEnglish(v); })
      .catch(e => live && setEnglish({ status: 'error', text: e.message }));
    return () => { live = false; };
  }, [text, on]);
  return english;
}

/**
 * What a piece of text means, at a glance: the line with furigana, each word's meaning (and how it was
 * conjugated), the grammar patterns in it, and its English when that's switched on. Words and patterns
 * can be opened for the full dictionary or grammar entry.
 */
export default function MeaningCard({ block, english = false, onWord, onGrammar, children }) {
  const translation = useTranslation(block.text, english && block.status === 'done');
  const patterns = (block.sentences || []).flatMap(s => s.detected);
  const words = block.words || [];
  return (
    <div className="mcard">
      <div className="mline" lang="ja">{block.sentences.map((s, i) => <span key={i}><JpItems items={s.items} /></span>)}</div>
      {translation && <div className={'men' + (translation.status === 'error' ? ' muted' : '')}>{translation.status === 'loading' ? 'Translating…' : translation.text}</div>}
      {words.length > 0 && (
        <ul className="mwords">
          {words.map(w => (
            <li key={w.base}>
              <button className="mw link-plain" lang="ja" disabled={!onWord} onClick={() => onWord?.(w.item)} title={onWord ? 'Open in the dictionary' : undefined}>
                <Ruby parts={w.head} word={w.base} /></button>
              <span className="mg">{w.gloss}{w.steps.length > 0 && <span className="msteps"> · {w.steps.join(', ')}</span>}</span>
            </li>
          ))}
        </ul>
      )}
      {patterns.length > 0 && (
        <div className="mpats">{patterns.map(p => (
          <button key={p.id} className="mpat" lang="ja" disabled={!onGrammar} onClick={() => onGrammar?.(p.id)}>{p.short} <small>{p.meaning}</small></button>
        ))}</div>
      )}
      {children}
    </div>
  );
}
