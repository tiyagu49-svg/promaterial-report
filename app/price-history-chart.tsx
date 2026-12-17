import { useState, type KeyboardEvent, type PointerEvent } from "react";

type Props = { dates: readonly string[]; prices: readonly number[]; unit: string; priceKind: string };

const number = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 10 });
const PLOT_WIDTH = 1000;
const PLOT_HEIGHT = 240;

export function PriceHistoryChart({ dates, prices, unit, priceKind }: Props) {
  const [selected, setSelected] = useState<number | null>(null);
  const points = prices.length === dates.length ? prices.flatMap((price, index) => {
    const date = dates[index];
    return /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(price) ? [{ date, price }] : [];
  }).sort((a, b) => a.date.localeCompare(b.date)) : [];

  if (!points.length) return <div className="empty-record">暂无可核验的历史日期和价格。</div>;

  const last = points.length - 1;
  const activeIndex = Math.min(selected ?? last, last);
  const active = points[activeIndex];
  const values = points.map(point => point.price);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || Math.abs(max) * 0.02 || 1;
  const rawStep = span / 4;
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const step = [1, 2, 2.5, 5, 10].find(value => value * magnitude >= rawStep)! * magnitude;
  const bottomTick = Math.floor((min - span * 0.05) / step);
  const topTick = Math.ceil((max + span * 0.05) / step);
  const priceTicks = Array.from({ length: topTick - bottomTick + 1 }, (_, index) => (topTick - index) * step);
  const x = (index: number) => last ? index / last * PLOT_WIDTH : PLOT_WIDTH / 2;
  const y = (price: number) => (topTick * step - price) / ((topTick - bottomTick) * step) * PLOT_HEIGHT;
  const dateTickCount = Math.min(points.length, 5);
  const dateTicks = Array.from({ length: dateTickCount }, (_, index) => Math.round(index * last / Math.max(1, dateTickCount - 1)));
  const spansYears = points[0].date.slice(0, 4) !== points[last].date.slice(0, 4);

  function selectPoint(event: PointerEvent<SVGSVGElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    const fraction = Math.max(0, Math.min(1, (event.clientX - left) / width));
    setSelected(Math.round(fraction * last));
  }

  function handleKey(event: KeyboardEvent<SVGSVGElement>) {
    const direction = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
    if (event.key === "Home") setSelected(0);
    else if (event.key === "End") setSelected(last);
    else if (direction) setSelected(Math.max(0, Math.min(last, activeIndex + direction)));
    else return;
    event.preventDefault();
  }

  return (
    <figure className="price-history">
      <figcaption className="price-history-header">
        <div><strong>历史走势</strong><span>{priceKind ? `${priceKind} · ` : ""}价格（{unit}）</span></div>
        <output className="price-history-readout" aria-live="off">
          <time dateTime={active.date}>{active.date}</time><b>{number.format(active.price)} {unit}</b>
        </output>
      </figcaption>
      <div className="price-history-grid">
        <svg className="price-history-plot" viewBox={`0 0 ${PLOT_WIDTH} ${PLOT_HEIGHT}`} preserveAspectRatio="none"
          tabIndex={0} role="slider" aria-label="历史价格，使用方向键逐点查看" aria-orientation="horizontal"
          aria-valuemin={0} aria-valuemax={last} aria-valuenow={activeIndex}
          aria-valuetext={`${active.date}，${number.format(active.price)} ${unit}`}
          onPointerMove={selectPoint} onPointerDown={selectPoint} onKeyDown={handleKey}>
          <g className="price-history-gridlines">
            {priceTicks.map(price => <line key={price} x1={0} x2={PLOT_WIDTH} y1={y(price)} y2={y(price)} />)}
            {dateTicks.map(index => <line key={index} x1={x(index)} x2={x(index)} y1={0} y2={PLOT_HEIGHT} />)}
          </g>
          <polyline className="price-history-line" fill="none"
            points={points.map((point, index) => `${x(index)},${y(point.price)}`).join(" ")} />
          <g className="price-history-crosshair">
            <line x1={x(activeIndex)} x2={x(activeIndex)} y1={0} y2={PLOT_HEIGHT} />
            <line x1={0} x2={PLOT_WIDTH} y1={y(active.price)} y2={y(active.price)} />
          </g>
          <line className="price-history-marker" x1={x(activeIndex)} x2={x(activeIndex)}
            y1={y(active.price)} y2={y(active.price)} />
        </svg>
        <div className="price-history-prices" aria-label="价格刻度">
          {priceTicks.map(price => <span key={price} style={{ top: `${y(price) / PLOT_HEIGHT * 100}%` }}>{number.format(price)}</span>)}
        </div>
        <div className="price-history-dates" aria-label="报价日期">
          {dateTicks.map((index, tick) => <time key={index} dateTime={points[index].date}
            className={dateTickCount === 5 && tick % 2 === 1 ? "price-history-extra-date" : undefined}
            style={{ left: `${x(index) / PLOT_WIDTH * 100}%`, translate: `${last === 0 ? -50 : index === 0 ? 0 : index === last ? -100 : -50}%` }}>
            {spansYears ? points[index].date : points[index].date.slice(5)}
          </time>)}
        </div>
        <span className="price-history-axis-label">日期</span>
      </div>
    </figure>
  );
}
