import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api, store } from '../api.js';
import { Busy } from '../components/Japanese.jsx';
import { EnglishModeControl, Sentence, useEnglishMode, useExplain } from '../components/Sentence.jsx';

export default function ReadView({ onLookup, onOpenGrammar, aiEnabled }) {
  const [text, setText] = useState(() => store.get('read', ''));
  // One box, two states: 'edit' is where you paste; 'read' is the sentence-by-sentence breakdown.
  const [mode, setMode] = useState('edit');
  const [sentences, setSentences] = useState([]);
  const [englishMode] = useEnglishMode();
  const [selected, setSelected] = useState(null);    // "sentenceIndex:itemIndex"
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const input = useRef(null);
  const { ai, explain, explainAll, stop } = useExplain(() => sentences.map(s => s.text).join(''));

  useEffect(() => { store.set('read', text); }, [text]);
  useLayoutEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = el.scrollHeight + 2 + 'px';
  }, [text, mode]);

  async function breakDown() {
    if (!text.trim()) { input.current?.focus(); return; }
    setError(''); setBusy(true); setSelected(null);
    try {
      setSentences((await api.post('/api/read', { text })).sentences);
      setMode('read');
    } catch (e) { setError(e.message); }
    setBusy(false);
  }

  if (mode === 'edit') {
    return (
      <section className="view" aria-label="Read">
        <textarea className="sheet" ref={input} lang="ja" placeholder="日本語の文をここに貼り付けてください。" aria-label="Japanese text to read"
          autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false} value={text} onChange={e => setText(e.target.value)}
          onKeyDown={e => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); breakDown(); } }} />
        <div className="row">
          {error && <span className="muted">{error}</span>}<span className="grow" />
          {busy && <Busy label="Breaking it down…" />}
          <button className="btn primary" onClick={breakDown} disabled={!text.trim() || busy} title="Ctrl/⌘ + Enter">Break it down</button>
        </div>
      </section>
    );
  }

  return (
    <section className="view" aria-label="Read">
      <div className="readbar">
        <button className="btn" onClick={() => setMode('edit')}>← Edit text</button>
        <span className="grow" />
        {englishMode !== 'guess' && <button className="btn" onClick={() => explainAll(sentences)}>Explain every sentence</button>}
        <EnglishModeControl />
      </div>
      <div className="legend" aria-label="Underline colors">
        {[['n', 'noun'], ['v', 'verb'], ['adj', 'adjective'], ['adv', 'adverb'], ['p', 'particle'], ['aux', 'copula / auxiliary']].map(([c, name]) =>
          <span key={c}><i style={{ background: `var(--pos-${c})` }} />{name}</span>)}
      </div>
      {!aiEnabled && <div className="muted tiny">Explanations and English need an Anthropic API key on the server (see the README). The word-by-word breakdown works without one.</div>}

      <div className="pos">
        {sentences.map((s, si) => (
          <Sentence key={si + s.text} sentence={s} ai={ai[s.text]} englishMode={englishMode}
            selected={selected?.startsWith(si + ':') ? Number(selected.split(':')[1]) : null}
            onPick={(item, i) => { setSelected(si + ':' + i); onLookup(item); }}
            onExplain={guess => explain(s, guess)} onStop={() => stop(s.text)} onOpenGrammar={onOpenGrammar} />
        ))}
      </div>
    </section>
  );
}
