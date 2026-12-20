import { useEffect, useRef, useState } from 'react';
import { api, store } from '../api.js';
import { Busy, GrammarChip, Word } from './Japanese.jsx';

// How English is revealed: never until asked, only after you have written your own guess, or straight away.
const ENGLISH_MODES = [['hidden', 'Hidden'], ['guess', 'Guess first'], ['shown', 'Shown']];
const VERDICT = { right: 'Right', close: 'Close', off: 'Off' };

// The English mode is one choice shared by the Read and Play views, so both follow a change at once.
let englishMode = store.get('english', 'guess');
const followers = new Set();
export function useEnglishMode() {
  const [mode, setMode] = useState(englishMode);
  useEffect(() => { followers.add(setMode); return () => followers.delete(setMode); }, []);
  const change = next => { englishMode = next; store.set('english', next); followers.forEach(f => f(next)); };
  return [mode, change];
}

export function EnglishModeControl() {
  const [mode, setMode] = useEnglishMode();
  return (
    <div className="seg" role="group" aria-label="English">
      <span className="muted tiny">English</span>
      {ENGLISH_MODES.map(([id, label]) => <button key={id} aria-pressed={mode === id} onClick={() => setMode(id)}>{label}</button>)}
    </div>
  );
}

/** Claude's explanations for a set of sentences, keyed by sentence text so a repeat costs nothing. */
export function useExplain(getContext) {
  const [ai, setAi] = useState({});                  // sentence text -> { status, data | message }
  const controllers = useRef({});
  async function explain(sentence, guess = '') {
    const key = sentence.text;
    if (ai[key]?.status === 'loading' || ai[key]?.status === 'done') return ai[key];
    const c = (controllers.current[key] = new AbortController());
    setAi(a => ({ ...a, [key]: { status: 'loading' } }));
    let result;
    try {
      const data = await api.post('/api/ai/explain', { sentence: key, context: getContext(), guess }, c.signal);
      result = { status: 'done', data };
    } catch (e) {
      result = e.code === 'cancelled' ? undefined : { status: 'error', message: e.message };
    }
    setAi(a => ({ ...a, [key]: result }));
    return result;
  }
  async function explainAll(sentences) {
    const todo = sentences.filter(s => !ai[s.text] || ai[s.text].status === 'error');
    let next = 0, failed = false;
    const worker = async () => {
      while (next < todo.length && !failed) {
        const r = await explain(todo[next++]);
        if (r?.status === 'error') failed = true;     // stop the queue; each sentence offers its own retry
      }
    };
    await Promise.all([worker(), worker()]);
  }
  return { ai, explain, explainAll, stop: key => controllers.current[key]?.abort() };
}

/** Claude's explanation of a sentence: the translation, its chunks, the grammar in it and any notes. */
export function Explanation({ data, onOpenGrammar }) {
  return (
    <>
      <div className="en-line en-only"><div>{data.translation}</div>{data.literal && <div className="lit">Word for word: {data.literal}</div>}</div>
      {data.parts.length > 0 && (
        <div className="tablewrap"><table className="parts"><tbody>
          {data.parts.map((p, i) => (
            <tr key={i}><td lang="ja">{p.text}</td><td><div className="role">{p.role}</div><div className="en-only">{p.en}</div></td></tr>
          ))}
        </tbody></table></div>
      )}
      {data.grammar.map((g, i) => (
        <div className="gnote" key={i}>
          <div className="chips">
            {g.entry ? <GrammarChip entry={g.entry} onOpen={onOpenGrammar} /> : <span className="chip" lang="ja">{g.pattern}</span>}
            {g.where && <span className="muted" lang="ja">{g.where}</span>}
          </div>
          <div>{g.note}</div>
        </div>
      ))}
      {data.notes && <div className="muted">{data.notes}</div>}
    </>
  );
}

/** One analyzed sentence: tappable words, spotted patterns, and (on request) Claude's explanation. */
export function Sentence({ sentence, ai, englishMode, selected, onPick, onExplain, onStop, onOpenGrammar }) {
  const [showEnglish, setShowEnglish] = useState(false);   // the per-sentence toggle used in "Hidden" mode
  const [guess, setGuess] = useState('');
  const data = ai?.status === 'done' ? ai.data : null;
  const loading = ai?.status === 'loading';
  const english = englishMode === 'shown' || (englishMode === 'guess' && !!data) || showEnglish;
  const guessing = englishMode === 'guess' && !data;       // waiting for the reader's own attempt

  const toggleEnglish = () => {
    if (!showEnglish && !ai) onExplain();
    setShowEnglish(v => !v);
  };
  const submitGuess = e => { e.preventDefault(); if (guess.trim() && !loading) onExplain(guess.trim()); };

  return (
    <div className={'sent' + (english ? ' show-en' : '')}>
      <div className="jp-line" lang="ja">
        {sentence.items.map((it, i) => it.t === 'w'
          ? <Word key={i} item={it} onPick={item => onPick(item, i)} selected={selected === i} />
          : <span key={i}>{it.s}</span>)}
      </div>

      {guessing && !loading && (
        <form className="guessrow" onSubmit={submitGuess}>
          <input className="intent" type="text" placeholder="What do you think this means?" aria-label="Your guess at the English meaning"
            autoComplete="off" value={guess} onChange={e => setGuess(e.target.value)} />
          <button className="btn primary" type="submit" disabled={!guess.trim()}>Check my guess</button>
          <button className="link" type="button" onClick={() => onExplain()}>Skip, just show me</button>
        </form>
      )}
      {loading && <Busy label={guessing && guess.trim() ? 'Checking your guess…' : 'Explaining…'} onStop={onStop} />}
      {ai?.status === 'error' && <div className="row"><span className="muted">{ai.message}</span><button className="link" onClick={() => onExplain(guessing ? guess.trim() : '')}>Try again</button></div>}

      {data ? (
        <>
          {data.guess && (
            <div className="graded">
              <div className="row"><span className={'pill ' + data.guess.verdict}>{VERDICT[data.guess.verdict] || 'Checked'}</span><span className="muted tiny">Your guess</span></div>
              <div className="yours">{data.guess.text}</div>
              <div>{data.guess.feedback}</div>
            </div>
          )}
          <Explanation data={data} onOpenGrammar={onOpenGrammar} />
        </>
      ) : sentence.detected.length > 0 && (
        <div className="chips"><span className="muted tiny">Patterns spotted</span>
          {sentence.detected.map(g => <GrammarChip key={g.id} entry={g} maybe onOpen={onOpenGrammar} />)}</div>
      )}

      {englishMode !== 'guess' && (!ai || englishMode === 'hidden') && (
        <div className="row">
          {!ai && <button className="btn" onClick={() => onExplain()}>Explain</button>}
          <span className="grow" />
          {englishMode === 'hidden' && <button className="link" onClick={toggleEnglish}>{showEnglish ? 'Hide English' : 'Show English'}</button>}
        </div>
      )}
    </div>
  );
}
