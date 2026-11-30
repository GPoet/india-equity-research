"use client";

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore } from "react";

import { api, ApiError, type Paper, type PaperBook } from "@/lib/api";
import { inrShort, pct, rupees } from "@/lib/format";

const AMOUNT_KEY = "eqr.paper.amount";
const CAPACITY_SHARE = 0.05; // above ~5% of a day's value traded, your own order moves the price

function longDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

// The amount per trade, remembered in this browser (prerendered pages use the default).
const DEFAULT_AMOUNT = 100000;
const amountListeners = new Set<() => void>();
let chosen: number | null = null;

function readAmount(): number {
  if (chosen !== null) return chosen;
  try {
    const v = Number(window.localStorage.getItem(AMOUNT_KEY));
    return Number.isFinite(v) && v >= 1000 ? v : DEFAULT_AMOUNT;
  } catch {
    return DEFAULT_AMOUNT;
  }
}

function saveAmount(v: number): void {
  chosen = v;
  try {
    window.localStorage.setItem(AMOUNT_KEY, String(v));
  } catch {
    /* storage blocked: the amount lasts until the page is closed */
  }
  amountListeners.forEach((l) => l());
}

function useAmount(): number {
  return useSyncExternalStore(
    (l) => {
      amountListeners.add(l);
      return () => amountListeners.delete(l);
    },
    readAmount,
    () => DEFAULT_AMOUNT,
  );
}

function Stock({ s }: { s: { key: string; ticker: string; name: string; link: string | null } }) {
  const bse = s.key.startsWith("BSE:");
  return (
    <>
      {bse ? (
        s.link ? (
          <a href={s.link} target="_blank" rel="noreferrer noopener" className="strong-link">{s.ticker}</a>
        ) : (
          <strong>{s.ticker}</strong>
        )
      ) : (
        <Link href={`/company/${encodeURIComponent(s.key)}`} className="strong-link">{s.ticker}</Link>
      )}
      {bse && <> <span className="tag plain" title="Listed only on BSE">BSE</span></>}
      <div className="stock-name">{s.name}</div>
    </>
  );
}

function Signed({ x, children }: { x: number; children: React.ReactNode }) {
  return <span className={x > 0 ? "up" : x < 0 ? "down" : "muted"}>{children}</span>;
}

function TooBig({ amount, turnover }: { amount: number; turnover: number }) {
  if (amount <= turnover * CAPACITY_SHARE) return null;
  return (
    <div className="stock-name" title={`Trades about ${inrShort(turnover)} a day: an order of ${inrShort(amount)} would move the price`}>
      too big to fill cleanly
    </div>
  );
}

function Summary({ book, k }: { book: PaperBook; k: number }) {
  const s = book.summary;
  if (!s.trades) return <p className="small muted">No closed trades yet.</p>;
  const capital = (s.capital ?? 0) * k;
  return (
    <div className="paper-sums">
      <div>
        <span className="paper-big"><Signed x={s.pat ?? 0}>{rupees((s.pat ?? 0) * k)}</Signed></span>
        <span className="small muted">profit after costs and tax on {rupees(capital)} ({book.rules.max_open} slots of {rupees(book.position * k)})</span>
      </div>
      <div>
        <span className="paper-big"><Signed x={s.return_on_capital ?? 0}>{pct(s.return_on_capital, true)}</Signed></span>
        <span className="small muted">on that capital, {longDate(s.from)} to {longDate(s.to)}</span>
      </div>
      <div>
        <span className="paper-big">{s.won} of {s.trades}</span>
        <span className="small muted">trades made money after costs; {s.reached_target} reached the target, {s.crashed} fell 20% or more</span>
      </div>
      <div>
        <span className="paper-big">{pct(s.median_gross, true)}</span>
        <span className="small muted">median trade before costs and tax (average {pct(s.avg_gross, true)}), held {Math.round(s.avg_held ?? 0)} trading days on average</span>
      </div>
      {(() => {
        const pats = book.closed.map((t) => t.pat).sort((a, b) => b - a);
        const total = pats.reduce((a, b) => a + b, 0);
        const top3 = pats.slice(0, 3).reduce((a, b) => a + b, 0);
        if (pats.length < 6 || total <= 0) return null;
        return (
          <p className="small" style={{ gridColumn: "1 / -1" }}>
            The three best trades made {rupees(top3 * k)} before set-off. Without them the book would show{" "}
            <Signed x={total - top3}>{rupees((total - top3) * k)}</Signed>. A few big winners carry the result, so expect long dull or
            losing stretches between them.
          </p>
        );
      })()}
      <p className="small muted" style={{ gridColumn: "1 / -1" }}>
        Costs {rupees((s.costs ?? 0) * k)}. Tax {rupees((s.tax ?? 0) * k)}: 20% short-term capital gains plus 4% cess, with each financial
        year&apos;s losses set off against its gains
        {s.tax_by_fy && ` (${Object.entries(s.tax_by_fy).map(([fy, t]) => `${fy} ${rupees(t * k)}`).join(", ")})`}. Per-trade tax below
        is before set-off.
      </p>
    </div>
  );
}

function Calls({ book, amount }: { book: PaperBook; amount: number }) {
  if (book.buy_calls.length === 0) return null;
  return (
    <>
      <h3 className="paper-h">Buy calls for the next trading day</h3>
      <p className="small muted">Made at the close of {longDate(book.last_day)}. The book buys these at the next close.</p>
      <ul className="paper-calls">
        {book.buy_calls.map((c) => (
          <li key={c.key}>
            <Stock s={c} />
            <span className="small muted">
              odds of the target {pct(c.p_gain, false, 0)}, crash odds {pct(c.p_crash, false, 0)}
            </span>
            <TooBig amount={amount} turnover={c.turnover} />
          </li>
        ))}
      </ul>
    </>
  );
}

function OpenTable({ book, k, amount }: { book: PaperBook; k: number; amount: number }) {
  if (book.open.length === 0) return <p className="small muted">Nothing open.</p>;
  return (
    <div className="table-scroll">
      <table className="scan-table">
        <thead>
          <tr>
            <th>Stock</th>
            <th>Bought</th>
            <th className="num">Buy price</th>
            <th className="num">Last close</th>
            <th className="num">Days held</th>
            <th className="num">Gain</th>
            <th className="num" title="If sold at the last close, after costs and tax">Profit after tax now</th>
            <th>Sell call</th>
          </tr>
        </thead>
        <tbody>
          {book.open.map((p) => (
            <tr key={p.key}>
              <td><Stock s={p} /><TooBig amount={amount} turnover={p.turnover} /></td>
              <td>{longDate(p.buy_day)}</td>
              <td className="num">{rupees(p.buy_price, true)}</td>
              <td className="num">{rupees(p.last_price, true)}<div className="stock-name">{longDate(p.last_day)}</div></td>
              <td className="num">{p.held}</td>
              <td className="num"><Signed x={p.gross}>{pct(p.gross, true)}</Signed></td>
              <td className="num"><Signed x={p.pat}>{rupees(p.pat * k)}</Signed></td>
              <td>
                {p.sell_call ? (
                  <span className="tag bad" title={`Called at the close of ${longDate(p.sell_signal)}; sells at the next close`}>Sell: {p.sell_call}</span>
                ) : (
                  <span className="muted small">hold</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TradeLog({ book, k, amount }: { book: PaperBook; k: number; amount: number }) {
  const [all, setAll] = useState(false);
  if (book.closed.length === 0) return <p className="small muted">No closed trades yet.</p>;
  const rows = all ? book.closed : book.closed.slice(0, 50);
  return (
    <>
      <div className="table-scroll">
        <table className="scan-table">
          <thead>
            <tr>
              <th>Stock</th>
              <th>Bought</th>
              <th className="num">Buy price</th>
              <th>Sold</th>
              <th className="num">Sell price</th>
              <th>Why sold</th>
              <th className="num">Days</th>
              <th className="num">Gain</th>
              <th className="num">Profit</th>
              <th className="num">Costs</th>
              <th className="num">Tax</th>
              <th className="num">After tax</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((t) => (
              <tr key={t.key + t.buy_day}>
                <td><Stock s={t} /><TooBig amount={amount} turnover={t.turnover} /></td>
                <td>{longDate(t.buy_day)}</td>
                <td className="num">{rupees(t.buy_price, true)}</td>
                <td>{longDate(t.sell_day)}</td>
                <td className="num">{rupees(t.sell_price, true)}</td>
                <td className="small">{t.reason}</td>
                <td className="num">{t.held}</td>
                <td className="num"><Signed x={t.gross}>{pct(t.gross, true)}</Signed></td>
                <td className="num">{rupees(t.pnl * k)}</td>
                <td className="num muted">{rupees(t.costs * k)}</td>
                <td className="num muted">{rupees(t.tax * k)}</td>
                <td className="num"><strong><Signed x={t.pat}>{rupees(t.pat * k)}</Signed></strong></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {book.closed.length > 50 && (
        <p className="small" style={{ marginTop: "0.75rem" }}>
          <button className="link" onClick={() => setAll((v) => !v)}>
            {all ? "Show the latest 50" : `Show all ${book.closed.length} trades`}
          </button>
        </p>
      )}
      <p className="small muted" style={{ marginTop: "0.5rem" }}>
        Gains are worked out on prices adjusted for splits and bonuses, so the gain can differ from the two prices shown when a
        split fell in between.
      </p>
    </>
  );
}

export function PaperView() {
  const [data, setData] = useState<Paper | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"live" | "backtest">("live");
  const amount = useAmount();

  useEffect(() => {
    let live = true;
    api.paper().then(
      (d) => {
        if (!live) return;
        setData(d);
        if (!d.live?.summary.trades && !d.live?.open.length && d.backtest) setTab("backtest");
      },
      (e) => live && setError(e instanceof ApiError ? e.message : "Could not load the paper trades"),
    );
    return () => {
      live = false;
    };
  }, []);

  const book = tab === "live" ? data?.live : data?.backtest;
  const k = book ? amount / book.position : 1;
  return (
    <article>
      <h1 style={{ fontSize: "var(--step-2)", fontWeight: 800 }}>Paper trades</h1>
      <p className="muted" style={{ margin: "0.5rem 0 1.25rem", maxWidth: "46rem" }}>
        The gem agent trades a pretend account on its own calls. It buys the top-ranked gems and sells when its exit rule fires,
        and every trade is logged with dates, prices, costs, tax and profit after tax. A call made at one day&apos;s close fills at
        the next day&apos;s close, because it can only be known after the market shuts.
      </p>
      {error && <p className="error">{error}</p>}
      {data?.missing && <p className="muted">The paper book starts after the next scheduled scan.</p>}
      {data && !data.missing && (
        <>
          <div className="paper-bar">
            <div className="chips" role="group" aria-label="Which book">
              <button className="chip" aria-pressed={tab === "live"} onClick={() => setTab("live")}>Live book</button>
              <button className="chip" aria-pressed={tab === "backtest"} onClick={() => setTab("backtest")} disabled={!data.backtest}>
                Backtest on unseen data
              </button>
            </div>
            <label className="small">
              <span className="filter-label">Amount per trade</span>{" "}
              <select className="filter-select" value={amount} onChange={(e) => saveAmount(Number(e.target.value))}>
                {[25000, 50000, 100000, 200000, 500000, 1000000].map((v) => (
                  <option key={v} value={v}>{rupees(v)}</option>
                ))}
              </select>
            </label>
          </div>
          {!book && <p className="muted">{tab === "live" ? "The live book has not started yet." : "The backtest appears after the next model refit."}</p>}
          {book && (
            <>
              <p className="note">
                {tab === "live" ? (
                  <>Running since {longDate(book.started)}, last updated with the close of {longDate(book.last_day)}. </>
                ) : (
                  data.backtest && (
                    <>
                      The same agent and rule replayed from {longDate(data.backtest.tested_from)} with a model fitted only on data up
                      to {longDate(data.backtest.model_fitted_to)}, so it never saw these days. The exit rule was picked on 2024, also
                      before this stretch.{" "}
                    </>
                  )
                )}
                Rule: {book.rules_text} Only stocks trading ₹20 lakh+ a day are bought, so a ₹1 lakh order can fill.
                {book.missed > 0 && ` ${book.missed} calls were not filled because the stock did not trade the next day.`}
              </p>
              <Summary book={book} k={k} />
              {tab === "live" && <Calls book={book} amount={amount} />}
              <h3 className="paper-h">Open positions</h3>
              <OpenTable book={book} k={k} amount={amount} />
              <h3 className="paper-h">Trade log</h3>
              <TradeLog book={book} k={k} amount={amount} />
              <p className="small muted" style={{ marginTop: "1rem" }}>
                Limits: fills assume you could trade at the closing price. A stock locked at its upper circuit often cannot be bought
                at all, and SME shares trade only in fixed lots. Red-flag filtering applies to the live book only, because past red
                flags were not recorded.
              </p>
            </>
          )}
        </>
      )}
    </article>
  );
}
