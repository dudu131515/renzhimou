import { type ReactNode, type Ref, useEffect, useRef } from "react";
import { Icon } from "../../shared/Icons";
import "./agent-canvas.css";

export function AgentCanvas({ suggestions, composer, conversation, feedback, turnCount, busy = false, topAction }: {
  suggestions?: ReactNode; composer: ReactNode; conversation?: ReactNode; feedback?: ReactNode;
  turnCount: number; busy?: boolean; topAction?: ReactNode;
}) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (turnCount || busy) end.current?.scrollIntoView?.({ block: "nearest" });
  }, [turnCount, busy]);
  return <section className="adc-agent" aria-label="经营智能助手">
    <header className="adc-agent-header">
      <span className="adc-agent-icon"><Icon name="activity" size={24}/></span>
      <h2>经营智能助手</h2>
      {topAction}
    </header>
    <div className="adc-agent-log" role="log" aria-label="经营对话" aria-live="polite">
      {!turnCount && !busy && <div className="adc-agent-welcome">
        <span className="adc-agent-emblem"><Icon name="activity" size={35}/></span>
        <h3>今天想了解什么？</h3>
        <p>输入经营问题，或接着上一轮追问。涉及经营数据时，可回查原报表。</p>
      </div>}
      {conversation}
      {busy && <p role="status" className="adc-agent-loading">正在查阅报表并生成解读…</p>}
      <div ref={end}/>
    </div>
    <footer className="adc-agent-footer">{feedback}{composer}{suggestions}</footer>
  </section>;
}

export function AgentTurn({ prompt, children }: { prompt: string; children: ReactNode }) {
  return <article className="adc-agent-turn">
    <p className="adc-agent-prompt">{prompt}</p>
    <div className="adc-agent-answer"><span className="adc-agent-icon"><Icon name="activity" size={16}/></span>
      <div className="adc-agent-answer-body">{children}</div></div>
  </article>;
}

export function AgentProse({ answer }: { answer: string }) {
  return <div className="adc-agent-prose">
    {answer.split(/\n\s*\n/u).map((block, index) => <p key={index}>{block}</p>)}
  </div>;
}

export function AgentComposer({ question, change, submit, input, locked = false, busy = false }: {
  question: string; change: (value: string) => void; submit: () => void; input?: Ref<HTMLTextAreaElement>;
  locked?: boolean; busy?: boolean;
}) {
  function send() { if (question.trim() && !locked) submit(); }
  return <form className="adc-agent-composer" onSubmit={event => { event.preventDefault(); send(); }}>
    <textarea ref={input} aria-label="经营问题" value={question} maxLength={160} rows={2} disabled={locked}
      placeholder="输入经营问题，Enter 发送"
      onChange={event => change(event.target.value)}
      onKeyDown={event => {
        if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
        event.preventDefault(); send();
      }}/>
    <button type="submit" disabled={locked || !question.trim()} aria-label="发送">
      {busy ? "正在分析" : "发送"} <Icon name="arrow" size={17}/></button>
  </form>;
}
