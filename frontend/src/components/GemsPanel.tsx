"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Volume } from "@/components/MarketOverview";
import { api, ApiError, type Gem, type Gems } from "@/lib/api";
import { passes, type Filters } from "@/lib/filters";
import { inrShort, pct, rupees } from "@/lib/format";

const SHOWN = 20;

function signalTone(signal: string | null): string {
  if (signal === "Undervalued") return "good";
  if (signal === "Overvalued") return "bad";
  if (signal === "Fairly valued") return "mid";
  return "plain";
}

function StockCell({ g }: { g: Gem }) {
  const bse = g.exchange === "BSE";
  const label = bse ? g.ticker : g.symbol;
  return (
    <>
      {bse ? (
        g.link ? (
          <a href={g.link} target="_blank" rel="noreferrer noopener" className="strong-link">{label}</a>
        ) : (
          <strong>{label}</strong>
        )
      ) : (
        <Link href={`/company/${encodeURIComponent(g.symbol)}`} className="strong-link">{label}</Link>
      )}
      {bse && <> <span className="tag plain" title="Listed only on BSE">BSE</span></>}
      <div className="stock-name">{g.name}</div>
    </>
  );
}

function TestNote({ data }: { data: Gems }) {
  const t = data.test;
  if (!t?.picks || !t.everything) return null;
  const bar = data.gain_bar ?? 0.2675;
  return (
    <p className="small muted" style={{ marginTop: "0.75rem" }}>
      How this was tested: fitted on 2022-24 and judged on {t.months} months of 2025-26 it never saw. Each month&apos;s top 20 cleared
      +{pct(bar, false, 1)} in the next quarter {pct(t.picks.hit_rate, false, 0)} of the time against {pct(t.everything.hit_rate, false, 0)} for
      every stock, crashed 20%+ {pct(t.picks.crash_rate, false, 0)} of the time ({pct(t.everything.crash_rate, false, 0)} for every stock), and
      returned {pct(t.picks.mean_after_tax, true)} after tax on average (median {pct(t.picks.median_after_tax, true)}).
      {t.liquid_picks && t.liquid_everything && (
        <>
          {" "}Most of that came from thinly traded small companies: among stocks trading ₹1 crore+ a day the picks cleared the bar{" "}
          {pct(t.liquid_picks.hit_rate, false, 0)} of the time (vs {pct(t.liquid_everything.hit_rate, false, 0)}) and returned{" "}
          {pct(t.liquid_picks.mean_after_tax, true)} after tax.
        </>
      )}{" "}
      A basket of the picks rarely made 20% after tax in a quarter; about one pick in four did on its own. Keep each position under
      the size shown, or your own order moves the price.
    </p>
  );
}

// Stocks with the best tested odds of a quarter big enough to clear 20% after tax and costs.
export function GemsPanel({ filters }: { filters: Filters }) {
  const [data, setData] = useState<Gems | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let live = true;
    api.gems().then(
      (d) => live && setData(d),
      (e) => live && setError(e instanceof ApiError ? e.message : "Could not load gems"),
    );
    return () => {
      live = false;
    };
  }, []);

  const matching = (data?.rows ?? []).filter((g) => passes(g, filters));
  const rows = showAll ? matching : matching.slice(0, SHOWN);
  return (
    <section className="card scan">
      <div className="card-head">
        <h2>Gems: odds of a 20%-after-tax quarter</h2>
      </div>
      <p className="card-note">
        Every listed company scored each trading day by a model of what came before big quarters: breakouts to new highs, momentum,
        volume surges, upper-circuit runs, liquidity and the market&apos;s mood. The bar is +{pct(data?.gain_bar ?? 0.2675, false, 1)} in
        three months, what 20% after 20.8% short-term tax and about 1.5% costs needs. Follows the filters above.
      </p>
      {error && <p className="error">{error}</p>}
      {data?.missing && <p className="small muted">The gem list appears after the next scheduled scan.</p>}
      {data && !data.missing && (
        <>
          {data.as_of && <p className="small muted" style={{ margin: "0.5rem 0" }}>Prices of {data.as_of}.</p>}
          {rows.length === 0 ? (
            <p className="small muted">No gems match the filters.</p>
          ) : (
            <div className="table-scroll">
              <table className="scan-table">
                <thead>
                  <tr>
                    <th className="num">#</th>
                    <th>Stock</th>
                    <th className="num">Price</th>
                    <th className="num">Volume</th>
                    <th className="num" title="Chance of clearing the bar within three months">Odds of +{pct(data.gain_bar ?? 0.2675, false, 0)}</th>
                    <th className="num" title="Chance of falling 20% or more within three months">Crash odds</th>
                    <th className="num">3 months</th>
                    <th className="num">From 52w high</th>
                    <th className="num" title="Volume over the last week against the last three months">Volume surge</th>
                    <th className="num" title="About 5% of a day's value traded: above this your own order moves the price">Position up to</th>
                    <th>Valuation</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((g, i) => (
                    <tr key={g.key}>
                      <td className="num muted">{i + 1}</td>
                      <td><StockCell g={g} /></td>
                      <td className="num">{rupees(g.price)}</td>
                      <td className="num"><Volume volume={g.volume} turnover={g.turnover} /></td>
                      <td className="num"><strong>{pct(g.p_gain, false, 0)}</strong></td>
                      <td className="num">{pct(g.p_crash, false, 0)}</td>
                      <td className="num"><span className={(g.ret_63 ?? 0) >= 0 ? "up" : "down"}>{g.ret_63 === null ? "–" : pct(Math.exp(g.ret_63) - 1, true, 0)}</span></td>
                      <td className="num">{g.from_high === null ? "–" : pct(g.from_high, true, 0)}</td>
                      <td className="num">{g.vol_surge === null ? "–" : `${g.vol_surge.toFixed(1)}×`}</td>
                      <td className="num">{inrShort(g.capacity)}</td>
                      <td>
                        <span className={`tag ${signalTone(g.signal)}`}>{g.signal ?? "Not scanned"}</span>
                        {g.red_flags.length > 0 && <div className="stock-name" title={g.red_flags.join("; ")}>red flags</div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {matching.length > SHOWN && (
            <p className="small" style={{ marginTop: "0.75rem" }}>
              <button className="link" onClick={() => setShowAll((v) => !v)}>
                {showAll ? "Show the top 20" : `Show all ${matching.length} that match the filters`}
              </button>
            </p>
          )}
          <TestNote data={data} />
        </>
      )}
    </section>
  );
}
