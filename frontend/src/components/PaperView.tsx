"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api, ApiError, type Paper, type PaperBook } from "@/lib/api";
import { inrShort, pct, rupees, shares } from "@/lib/format";

function longDate(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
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

function Signed({ x, children }: { x: number | null | undefined; children: React.ReactNode }) {
  const v = x ?? 0;
  return <span className={v > 0 ? "up" : v < 0 ? "down" : "muted"}>{children}</span>;
}

function DayMove({ x }: { x: number | null | undefined }) {
  if (x === null || x === undefined) return <span className="muted">–</span>;
  return <Signed x={x}>{pct(x, true)}</Signed>;
}

function Summary({ book }: { book: PaperBook }) {
  const s = book.summary;
  return (
    <div className="paper-sums">
      <div>
        <span className="paper-big"><Signed x={s.growth}>{rupees(s.equity)}</Signed></span>
        <span className="small muted">
          portfolio now, from {rupees(s.capital)} ({pct(s.growth, true)} before tax); {rupees(s.after_tax_equity)} after tax on gains
          already taken
        </span>
      </div>
      <div>
        <span className="paper-big">{rupees(s.invested)}</span>
        <span className="small muted">in {book.open.length} position{book.open.length === 1 ? "" : "s"}, {rupees(s.cash)} in cash</span>
      </div>
      <div>
        <span className="paper-big">{s.quarters_full ? `${s.quarters_met} of ${s.quarters_full}` : "–"}</span>
        <span className="small muted">full quarters that grew the portfolio +{pct(book.target_quarter, false, 1)} or more (the goal)</span>
      </div>
      <div>
        <span className="paper-big">{s.trades ? `${s.won} of ${s.trades}` : "–"}</span>
        <span className="small muted">
          {s.trades
            ? `trades made money after costs; ${s.reached_target} reached +${pct(book.target_quarter, false, 0)}, ${s.crashed} fell 20% or more. Worst fall from a peak ${pct(s.max_drawdown, false, 0)}`
            : "no trades closed yet"}
        </span>
      </div>
      {s.trades > 0 && (
        <p className="small muted" style={{ gridColumn: "1 / -1" }}>
          Costs {rupees(s.costs)}. Tax {rupees(s.tax)}: 20% short-term capital gains plus 4% cess, with each financial year&apos;s
          losses set off against its gains
          {s.tax_by_fy && Object.keys(s.tax_by_fy).length > 0 && ` (${Object.entries(s.tax_by_fy).map(([fy, t]) => `${fy} ${rupees(t)}`).join(", ")})`}.
          Per-trade tax below is before set-off.
        </p>
      )}
    </div>
  );
}

function Quarters({ book }: { book: PaperBook }) {
  const qs = book.summary.quarters ?? [];
  if (qs.length === 0) return null;
  return (
    <>
      <h3 className="paper-h">Quarter by quarter</h3>
      <div className="table-scroll">
        <table className="scan-table">
          <thead>
            <tr>
              <th>Quarter</th>
              <th className="num">Start</th>
              <th className="num">End</th>
              <th className="num">Growth</th>
              <th>Goal +{pct(book.target_quarter, false, 1)}</th>
            </tr>
          </thead>
          <tbody>
            {qs.map((q) => (
              <tr key={q.quarter}>
                <td>{q.quarter}{q.partial && <span className="muted small"> (to {longDate(q.to)})</span>}</td>
                <td className="num">{rupees(q.start)}</td>
                <td className="num">{rupees(q.end)}</td>
                <td className="num"><Signed x={q.growth}>{pct(q.growth, true)}</Signed></td>
                <td>
                  {q.partial ? <span className="muted small">in progress</span> : q.met ? <span className="tag good">met</span> : <span className="tag bad">missed</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted" style={{ marginTop: "0.5rem" }}>Growth of the whole portfolio, cash included, marked at each quarter&apos;s last close, before tax.</p>
    </>
  );
}

function Calls({ book }: { book: PaperBook }) {
  if (book.buy_calls.length === 0) return null;
  return (
    <>
      <h3 className="paper-h">Buy calls for the next trading day</h3>
      <p className="small muted">Made at the close of {longDate(book.last_day)}. The book buys these at the next close.</p>
      <div className="table-scroll">
        <table className="scan-table">
          <thead>
            <tr>
              <th>Stock</th>
              <th className="num">Size</th>
              <th className="num">Price</th>
              <th className="num">Volume</th>
              <th className="num">Day move</th>
              <th className="num">Odds of target</th>
              <th className="num">Crash odds</th>
            </tr>
          </thead>
          <tbody>
            {book.buy_calls.map((c) => (
              <tr key={c.key}>
                <td><Stock s={c} /></td>
                <td className="num">
                  {rupees(c.planned_size)}
                  <div className="stock-name">
                    trades {inrShort(c.turnover)} a day
                    {c.days_to_fill !== null && c.days_to_fill > 1 && `, about ${Math.min(5, Math.ceil(c.days_to_fill))} sessions to buy`}
                  </div>
                </td>
                <td className="num">{rupees(c.signal_price, true)}</td>
                <td className="num">{shares(c.signal_volume)}</td>
                <td className="num"><DayMove x={c.signal_change} /></td>
                <td className="num"><strong>{pct(c.p_gain, false, 0)}</strong></td>
                <td className="num">{pct(c.p_crash, false, 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function OpenTable({ book }: { book: PaperBook }) {
  if (book.open.length === 0) return <p className="small muted">Nothing open: the agent is in cash until a call clears its bar.</p>;
  return (
    <div className="table-scroll">
      <table className="scan-table">
        <thead>
          <tr>
            <th>Stock</th>
            <th>Bought</th>
            <th className="num" title="Money put in, and what it is worth at the last close">Size</th>
            <th className="num">Buy price</th>
            <th className="num">Last close</th>
            <th className="num" title="Shares traded on the last day">Volume</th>
            <th className="num" title="The stock's move on the last trading day">Day move</th>
            <th className="num">Days held</th>
            <th className="num">Gain</th>
            <th className="num" title="If sold at the last close, after costs and tax">Profit after tax now</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {book.open.map((p) => (
            <tr key={p.key}>
              <td><Stock s={p} /></td>
              <td>{longDate(p.buy_day)}</td>
              <td className="num">
                {rupees(p.size)}
                <div className="stock-name">
                  now {rupees(p.value)}, {pct(p.weight, false, 0)} of the book
                  {p.size < 0.99 * p.target && !p.sell_call && `; aiming for ${rupees(p.target)}`}
                </div>
              </td>
              <td className="num">{rupees(p.buy_price, true)}<div className="stock-name">average</div></td>
              <td className="num">{rupees(p.last_price, true)}<div className="stock-name">{longDate(p.last_day)}</div></td>
              <td className="num">{shares(p.volume)}</td>
              <td className="num"><DayMove x={p.change} /></td>
              <td className="num">{p.held}</td>
              <td className="num"><Signed x={p.gross}>{pct(p.gross, true)}</Signed></td>
              <td className="num"><Signed x={p.pat}>{rupees(p.pat)}</Signed></td>
              <td>
                {p.sell_call ? (
                  <span className="tag bad" title={`Called at the close of ${longDate(p.sell_signal)}; selling from the next session`}>
                    Sell: {p.sell_call}
                  </span>
                ) : (
                  <span className="muted small">{p.status}</span>
                )}
                {p.sell_call && p.sold_value > 0 && <div className="stock-name">{rupees(p.sold_value)} sold so far</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TradeLog({ book }: { book: PaperBook }) {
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
              <th className="num">Size</th>
              <th className="num">Buy price</th>
              <th className="num" title="Shares traded on the day it was bought">Volume</th>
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
                <td><Stock s={t} /></td>
                <td>{longDate(t.buy_day)}</td>
                <td className="num">{rupees(t.size)}</td>
                <td className="num">{rupees(t.buy_price, true)}<div className="stock-name">avg over {t.buy_sessions} session{t.buy_sessions === 1 ? "" : "s"}</div></td>
                <td className="num">{shares(t.volume)}</td>
                <td>{longDate(t.sell_day)}</td>
                <td className="num">{rupees(t.sell_price, true)}<div className="stock-name">avg over {t.sell_sessions} session{t.sell_sessions === 1 ? "" : "s"}</div></td>
                <td className="small">{t.reason}</td>
                <td className="num">{t.held}</td>
                <td className="num"><Signed x={t.gross}>{pct(t.gross, true)}</Signed></td>
                <td className="num">{rupees(t.pnl)}</td>
                <td className="num muted">{rupees(t.costs)}</td>
                <td className="num muted">{rupees(t.tax)}</td>
                <td className="num"><strong><Signed x={t.pat}>{rupees(t.pat)}</Signed></strong></td>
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
  const isPortfolio = book?.summary && "equity" in book.summary;
  return (
    <article>
      <h1 style={{ fontSize: "var(--step-2)", fontWeight: 800 }}>Paper trades</h1>
      <p className="muted" style={{ margin: "0.5rem 0 1.25rem", maxWidth: "46rem" }}>
        The gem agent runs a pretend ₹20 lakh portfolio on its own calls, aiming to grow it +27% a quarter. It holds at most five
        stocks, puts money only into its strongest calls, sizes each bet itself, and sells when its exit rule fires. A call made at
        one day&apos;s close is acted on from the next session, because it can only be known after the market shuts. In thinly
        traded stocks it buys and sells over several sessions, at most 5% of each day&apos;s trading, so its own orders don&apos;t move
        the price.
      </p>
      {error && <p className="error">{error}</p>}
      {data?.missing && <p className="muted">The paper book starts after the next scheduled scan.</p>}
      {data && !data.missing && (
        <>
          <div className="paper-bar">
            <div className="chips" role="group" aria-label="Which book">
              <button className="chip" aria-pressed={tab === "live"} onClick={() => setTab("live")}>Live portfolio</button>
              <button className="chip" aria-pressed={tab === "backtest"} onClick={() => setTab("backtest")} disabled={!data.backtest}>
                Backtest on unseen data
              </button>
            </div>
          </div>
          {(!book || !isPortfolio) && (
            <p className="muted">
              {tab === "live" ? "The ₹20 lakh portfolio starts with the next scheduled scan." : "The backtest appears after the next model refit."}
            </p>
          )}
          {book && isPortfolio && (
            <>
              <p className="note small">
                {tab === "live" ? (
                  <>Running since {longDate(book.started)}, last updated with the close of {longDate(book.last_day)}. </>
                ) : (
                  data.backtest && (
                    <>
                      Replayed from {longDate(data.backtest.tested_from)} with a model fitted only on data up to{" "}
                      {longDate(data.backtest.model_fitted_to)}, so it never saw these days. The odds bar, sizing and exit rule were picked
                      on 2024, also before this stretch.{" "}
                    </>
                  )
                )}
                {book.rules_text}
                {book.missed > 0 && ` ${book.missed} calls were not filled (the stock did not trade, or there was no room or cash).`}
              </p>
              <Summary book={book} />
              <Quarters book={book} />
              {tab === "live" && <Calls book={book} />}
              <h3 className="paper-h">Open positions</h3>
              <OpenTable book={book} />
              <h3 className="paper-h">Trade log</h3>
              <TradeLog book={book} />
              <p className="small muted" style={{ marginTop: "1rem" }}>
                Limits: fills assume you could trade at the closing price. A stock locked at its upper circuit often cannot be bought
                at all, and SME shares trade only in fixed lots. Red-flag filtering applies to the live portfolio only, because past red
                flags were not recorded.
              </p>
            </>
          )}
        </>
      )}
    </article>
  );
}
