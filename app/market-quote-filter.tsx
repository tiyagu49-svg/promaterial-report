import { useEffect, useId, useRef, useState } from "react";

type QuoteOption = {
  symbol: string;
  name: string;
  contract: string;
  specification: string;
};

export function matchesQuote(quote: QuoteOption, query: string) {
  const normalize = (value: string) => value.normalize("NFKC").toLowerCase();
  return normalize(`${quote.name} ${quote.symbol} ${quote.contract} ${quote.specification}`)
    .includes(normalize(query.trim()));
}

type Props = {
  quotes: QuoteOption[];
  query: string;
  selected: ReadonlySet<string>;
  onQueryChange: (query: string) => void;
  onToggle: (symbol: string) => void;
  onClear: () => void;
};

export function MarketQuoteFilter({ quotes, query, selected, onQueryChange, onToggle, onClear }: Props) {
  const id = useId();
  const listId = `${id}-list`;
  const input = useRef<HTMLInputElement>(null);
  const activeOption = useRef<HTMLLIElement>(null);
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(-1);
  const options = quotes.filter(quote => matchesQuote(quote, query));
  const active = open && highlight >= 0 ? options[highlight] : undefined;

  useEffect(() => {
    activeOption.current?.scrollIntoView({ block: "nearest" });
  }, [active]);

  function close() {
    setOpen(false);
    setHighlight(-1);
  }

  return (
    <div className="quote-filter" onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) close();
    }}>
      <label htmlFor={id}>
        搜索品种或合约{selected.size > 0 && <span> · 已选 {selected.size} 项</span>}
      </label>
      <div className="quote-filter-field">
        <input
          ref={input}
          id={id}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          aria-activedescendant={active ? `${id}-option-${highlight}` : undefined}
          autoComplete="off"
          value={query}
          placeholder="可多选，或输入名称、合约"
          onClick={() => setOpen(true)}
          onChange={event => {
            onQueryChange(event.target.value);
            setHighlight(-1);
            setOpen(true);
          }}
          onKeyDown={event => {
            if (event.nativeEvent.isComposing || event.keyCode === 229) return;
            if (event.key === "Escape" && open) {
              event.preventDefault();
              close();
            } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              setOpen(true);
              if (!options.length) return;
              const step = event.key === "ArrowDown" ? 1 : -1;
              setHighlight(index => !open || index < 0
                ? (step > 0 ? 0 : options.length - 1)
                : Math.max(0, Math.min(options.length - 1, index + step)));
            } else if (event.key === "Enter" && open) {
              event.preventDefault();
              if (active) onToggle(active.symbol);
              else if (options.length === 1) onToggle(options[0].symbol);
            }
          }}
        />
        {(selected.size > 0 || query) && (
          <button type="button" aria-label="清除品种筛选" onClick={() => {
            onClear();
            setHighlight(-1);
            setOpen(true);
            input.current?.focus();
          }}>×</button>
        )}
        <button type="button" aria-label={open ? "收起品种选项" : "展开品种选项"} aria-expanded={open}
          onClick={() => {
            if (open) close();
            else {
              input.current?.focus();
              setOpen(true);
            }
          }}>
          <span className="quote-filter-chevron" aria-hidden="true" />
        </button>
      </div>
      {open && (
        <div className="quote-filter-popup">
          <ul id={listId} role="listbox" aria-label="品种与合约" aria-multiselectable="true" className="quote-filter-list">
            {options.map((quote, index) => (
              <li
                key={quote.symbol}
                id={`${id}-option-${index}`}
                ref={index === highlight ? activeOption : undefined}
                role="option"
                aria-selected={selected.has(quote.symbol)}
                className={index === highlight ? "highlighted" : undefined}
                onMouseDown={event => event.preventDefault()}
                onClick={() => onToggle(quote.symbol)}
              >
                <span className="quote-filter-check" aria-hidden="true">{selected.has(quote.symbol) ? "✓" : ""}</span>
                <strong>{quote.name}</strong>
                <span>{quote.contract || quote.specification || quote.symbol}</span>
              </li>
            ))}
          </ul>
          {!options.length && <div role="status" className="quote-filter-empty">
            {quotes.length ? "没有匹配的品种或合约" : "当前视图暂无可选品种"}
          </div>}
        </div>
      )}
    </div>
  );
}
