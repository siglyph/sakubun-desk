import { useState } from 'react';
import { Busy, Ruby, Word } from './Japanese.jsx';
import { Explanation, useExplain } from './Sentence.jsx';

/** What a clicked word means: its dictionary form and reading, its first meaning, and how it was conjugated. */
function WordMeaning({ item, onDictionary }) {
  const steps = item.steps.map(s => (typeof s === 'string' ? s : s.label || s.jp)).filter(Boolean);
  return (
    <div className="mdetail">
      <div className="row">
        <span className="mhead" lang="ja"><Ruby parts={item.head || item.parts} word={item.base} /></span>
        <span className="muted tiny">{item.label}</span>
        <span className="grow" />
        {onDictionary && <button className="link tiny" onClick={() => onDictionary(item)}>Dictionary</button>}
      </div>
      <div>{item.gloss || <span className="muted">Not in the dictionary under this form.</span>}</div>
      {steps.length > 0 && <div className="muted tiny">{item.s} = {item.base} · {steps.join(' · ')}</div>}
    </div>
  );
}

/** What a clicked grammar pattern means. */
function PatternMeaning({ pattern, onGrammar }) {
  return (
    <div className="mdetail">
      <div className="row">
        <span className="mhead" lang="ja">{pattern.pattern}</span><span className="muted tiny">{pattern.tag}</span>
        <span className="grow" />
        {onGrammar && <button className="link tiny" onClick={() => onGrammar(pattern.id)}>Grammar entry</button>}
      </div>
      <div>{pattern.meaning}</div>
    </div>
  );
}

/**
 * A piece of text at a glance, with no English until it is asked for: the words with furigana, coloured by
 * part of speech, and the grammar patterns in it. Click a word or a pattern to see what it means;
 * "Translate & explain" asks Claude for the translation and an explanation of each sentence.
 */
export default function MeaningCard({ block, onWord, onGrammar, children }) {
  const [picked, setPicked] = useState(null);        // { word: item } or { pattern }
  const { ai, explainAll, stop } = useExplain(() => block.text);
  const sentences = block.sentences || [];
  const patterns = [...new Map(sentences.flatMap(s => s.detected).map(p => [p.id, p])).values()];
  const asked = sentences.some(s => ai[s.text]);
  const loading = sentences.some(s => ai[s.text]?.status === 'loading');
  const failed = sentences.find(s => ai[s.text]?.status === 'error');
  const pickWord = item => setPicked(p => (p?.word === item ? null : { word: item }));
  return (
    <div className="mcard">
      <div className="mline pos" lang="ja">
        {sentences.map((s, si) => (
          <span key={si}>{s.items.map((it, i) => it.t === 'w'
            ? <Word key={i} item={it} onPick={pickWord} selected={picked?.word === it} />
            : it.t === 'n' ? <br key={i} /> : <span key={i}>{it.s}</span>)}</span>
        ))}
      </div>
      {patterns.length > 0 && (
        <div className="chips">
          {patterns.map(p => (
            <button key={p.id} className={'chip' + (picked?.pattern === p ? ' on' : '')} lang="ja"
              onClick={() => setPicked(x => (x?.pattern === p ? null : { pattern: p }))}>{p.short}<small>{p.tag}</small></button>
          ))}
        </div>
      )}
      {picked?.word && <WordMeaning item={picked.word} onDictionary={onWord} />}
      {picked?.pattern && <PatternMeaning pattern={picked.pattern} onGrammar={onGrammar} />}
      {!asked && <div className="row"><button className="btn" onClick={() => explainAll(sentences)}>Translate &amp; explain</button><span className="grow" />{children}</div>}
      {loading && <Busy label="Translating and explaining…" onStop={() => sentences.forEach(s => stop(s.text))} />}
      {failed && !loading && (
        <div className="row"><span className="muted">{ai[failed.text].message}</span>
          <button className="link" onClick={() => explainAll(sentences)}>Try again</button></div>
      )}
      {sentences.map((s, i) => ai[s.text]?.status === 'done' && (
        <div className="mexplain show-en" key={i}>
          {sentences.length > 1 && <div className="muted tiny" lang="ja">{s.text}</div>}
          <Explanation data={ai[s.text].data} onOpenGrammar={onGrammar} />
        </div>
      ))}
      {asked && children && <div className="row"><span className="grow" />{children}</div>}
    </div>
  );
}
