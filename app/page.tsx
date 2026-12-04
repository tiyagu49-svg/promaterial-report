"use client";

import { useEffect, useMemo, useState } from "react";

type Quote = {
  name: string;
  price: number;
  unit: string;
  day_change: number;
  week_change: number;
  signal: string;
  source: string;
  updated_at: string;
  contract?: string;
  category: string;
};
type Feed = { quotes: Quote[]; source_name: string; as_of: string; message: string; freshness_label: string };
type ChatMessage = { role: "user" | "assistant"; content: string };

const groups = ["全部", "工业基本金属", "新能源与基本金属", "战略小金属", "贵金属"];
const fmt = (v: number) => new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(v);

export default function Home() {
  const [feed, setFeed] = useState<Feed | null>(null);
  const [error, setError] = useState("");
  const [group, setGroup] = useState("全部");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);

  useEffect(() => {
    fetch("/api/market").then(async (r) => {
      if (!r.ok) throw new Error("行情接口暂时不可用，请稍后刷新。");
      return r.json();
    }).then(setFeed).catch((e: Error) => setError(e.message));
  }, []);

  const visible = useMemo(() => (feed?.quotes ?? []).filter((q) => group === "全部" || q.category === group), [feed, group]);

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    const text = question.trim();
    if (!text || sending) return;
    const next = [...messages, { role: "user" as const, content: text }];
    setMessages(next); setQuestion(""); setSending(true);
    try {
      const response = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: next }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "助手暂时无法回答。");
      setMessages([...next, { role: "assistant", content: data.answer }]);
    } catch (err) {
      setMessages([...next, { role: "assistant", content: err instanceof Error ? err.message : "网络连接失败，请稍后重试。" }]);
    } finally { setSending(false); }
  }

  return <main className="shell">
    <header className="topbar"><a className="brand" href="#top"><span className="brand-mark">M</span><span>金属行情决策台<small>METALS MARKET INTELLIGENCE</small></span></a><div className="top-meta"><span className="pulse" />公开数据看板 <span className="divider" /> <a href="https://promaterial-report-2xc8a8yki3qyucks73s4yr.streamlit.app/" target="_blank" rel="noreferrer">打开 Streamlit 版本 ↗</a></div></header>
    <section className="hero" id="top"><div><div className="eyebrow">MARKET SNAPSHOT <span>{feed?.freshness_label ?? "连接数据中"}</span></div><h1>金属行情，<em>一屏掌握。</em></h1><p>来自交易所及公开渠道的行情与趋势信息，展示口径和数据时间一并标注。</p></div><div className="hero-stats"><div><b>{feed?.quotes.length ?? "—"}</b><span>可用品种</span></div><div><b>{feed ? new Date(feed.as_of).toLocaleDateString("zh-CN") : "—"}</b><span>最近数据日</span></div></div></section>
    <section className="market-section"><div className="section-head"><div><div className="eyebrow">MARKET BOARD</div><h2>金属行情</h2></div><div className="source-label">数据源：{feed?.source_name || "读取中"}</div></div>
      <nav className="filters">{groups.map((g) => <button key={g} className={g === group ? "active" : ""} onClick={() => setGroup(g)}>{g}</button>)}</nav>
      {error && <div className="notice">{error} {feed?.message}</div>}
      {!feed && !error && <div className="loading">正在读取官方行情数据…</div>}
      {feed && <div className="quote-grid">{visible.map((q) => <article className="quote-card" key={`${q.name}-${q.contract}`}><div className="quote-title"><div><span className="metal-dot" />{q.name}</div><span className="contract">{q.contract || "主力合约"}</span></div><div className="price">{fmt(q.price)}<small>{q.unit}</small></div><div className="changes"><span className={q.day_change >= 0 ? "up" : "down"}>日 {q.day_change > 0 ? "+" : ""}{fmt(q.day_change)}%</span><span className={q.week_change >= 0 ? "up" : "down"}>周 {q.week_change > 0 ? "+" : ""}{fmt(q.week_change)}%</span></div><p>{q.signal}</p><footer>{q.source} <span>{new Date(q.updated_at).toLocaleString("zh-CN", { hour12: false })}</span></footer></article>)}</div>}
      <p className="method-note">行情仅展示当前已接入且有有效趋势数据的品种；交易所收盘报价不代表盘中实时成交价。{feed?.message}</p>
    </section>
    <section className="assistant-section"><div className="assistant-intro"><div className="eyebrow">AI MARKET ASSISTANT</div><h2>行情助手</h2><p>基于当前页面行情回答问题，并区分数据事实与分析判断。</p><div className="assistant-tip">回答会引用当前可见行情。不要将模型分析视作投资建议。</div></div><div className="chat-panel"><div className="chat-head"><span className="assistant-avatar">AI</span><div><b>市场分析助手</b><small>行情上下文已连接</small></div><span className="online">在线</span></div><div className="chat-messages">{messages.length === 0 && <div className="welcome"><span>你好，我可以帮你解读当前金属行情。</span><small>例如：哪些品种本周走强？铜的周度趋势怎么样？</small></div>}{messages.map((m, i) => <div key={i} className={`message ${m.role}`}>{m.content}</div>)}{sending && <div className="message assistant">正在分析当前行情…</div>}</div><form className="chat-form" onSubmit={ask}><input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="问问行情助手…" maxLength={1000} /><button disabled={sending || !question.trim()}>发送 <span>↑</span></button></form></div></section>
    <footer className="page-footer"><span>© 金属行情决策台</span><span>行情数据按来源披露的时间和口径展示</span></footer>
  </main>;
}
