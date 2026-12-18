import { FormEvent, useState, type ReactNode } from "react";

export type IntelItem = {
  kind: "消息面" | "机构观点";
  category: string;
  title: string;
  takeaway: string;
  affected: string[];
  source: string;
  source_url: string;
  published_at: string;
  available: boolean;
};

export type IntelFeed = {
  items: IntelItem[];
  unavailable_sources: string[];
  discovery_note: string;
  fetched_at: string;
};

export function intelCard(item: IntelItem) {
  return (
    <article className={item.takeaway ? `intel-card ${item.category}` : "intel-card"} key={item.source_url + item.title}>
      <div className="intel-meta">
        {item.takeaway && <span className="intel-tag">{item.category}</span>}
        <time dateTime={item.published_at}>
          {new Date(item.published_at).toLocaleString("zh-CN", { hour12: false, timeZone: "Asia/Shanghai" })}
        </time>
        <span>·</span><span>{item.source}</span>
      </div>
      <a className="intel-title" href={item.source_url} target="_blank" rel="noreferrer">{item.title}</a>
      {item.takeaway && <>
        <div className="intel-takeaway">{item.takeaway}</div>
        <div className="intel-affected">关联：{item.affected.join(" · ")}</div>
      </>}
    </article>
  );
}

export function IndustryNews({ feed, defaultError, preview }: { feed: IntelFeed | null; defaultError: string; preview?: ReactNode }) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<IntelFeed | null>(null);
  const [searchError, setSearchError] = useState("");
  const [pending, setPending] = useState(false);

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const keyword = input.trim();
    if (pending || !keyword) return;
    setQuery(keyword);
    setPending(true);
    setResult(null);
    setSearchError("");
    try {
      const response = await fetch(`/api/intelligence?${new URLSearchParams({ q: keyword })}`, { cache: "no-store" });
      const data = await response.json();
      if (response.ok) setResult(data);
      else setSearchError(data.error || "联网搜索暂时不可用，请稍后重试。");
    } catch {
      setSearchError("联网搜索暂时不可用，请稍后重试。");
    } finally {
      setPending(false);
    }
  }

  function reset() {
    setInput("");
    setQuery("");
    setResult(null);
    setSearchError("");
  }

  const activeFeed = query ? result : feed;
  const error = query ? searchError : defaultError;
  const items = (activeFeed?.items ?? []).filter(item => item.available);
  const groups = ["消息面", "机构观点"] as const;

  return (
    <>
      <div className="intel-head"><div>
        {preview ? <h2>产业链资讯与机构观点</h2> : <h1>产业链资讯与机构观点</h1>}
        <p>默认展示稀土与战略小金属动态，也可联网搜索其他品种、企业或政策。</p>
      </div></div>
      <form className="intel-search" onSubmit={search} role="search" aria-label="联网搜索资讯">
        <input type="search" aria-label="资讯关键词" placeholder="例如：铜矿供应、碳酸锂、钢铁出口" maxLength={120}
          value={input} onChange={event => setInput(event.target.value)} />
        <button className="secondary-button intel-search-submit" disabled={pending || !input.trim()}>联网搜索</button>
        {query && <button type="button" className="secondary-button" onClick={reset} disabled={pending}>返回默认资讯</button>}
      </form>
      {preview && !query ? preview : <>
      <div role="status" aria-live="polite" className="intel-result-status">
        {pending ? `正在联网搜索「${query}」…` :
          activeFeed ? `${query ? `「${query}」的近 90 天结果` : "稀土与战略小金属资讯"} · 共 ${items.length} 条` :
            !error && "正在读取默认资讯…"}
      </div>
      {error && <div className="warning" role="alert">{error}</div>}
      {activeFeed && (
        <>
          {activeFeed.unavailable_sources.length > 0 && <div className="warning">部分资讯来源暂时不可用，未使用替代内容填充。</div>}
          {items.length === 0 ? <div className="empty-record">
            {query ? "未找到相关资讯，请尝试更短或更通用的关键词。" : "当前没有可展示的默认资讯。"}
          </div> : <div className="news-columns">
            {groups.map(kind => {
              const matching = items.filter(item => item.kind === kind);
              return <section key={kind}>
                <h2>{kind} · {matching.length}</h2>
                {matching.length ? matching.map(intelCard) : <div className="empty-record">暂无{kind}。</div>}
              </section>;
            })}
          </div>}
          <p className="muted">机构观点按来源名与标题关键词分类，不代表完整研报覆盖。</p>
          <details className="coverage"><summary>数据覆盖与来源</summary><p>{activeFeed.discovery_note}</p></details>
        </>
      )}
      </>}
    </>
  );
}
