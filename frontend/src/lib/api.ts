// Typed access to the FastAPI backend (proxied at /api by next.config.ts).

export type Lens = {
  key: string;
  name: string;
  school: string;
  kind: "value" | "score" | "screen" | "metric";
  applicable: boolean;
  value: number | null;
  verdict: string | null;
  summary: string;
  inputs: Record<string, number | string | null>;
  reason: string | null;
};

export type Blend = {
  low: number | null;
  mid: number | null;
  high: number | null;
  buy_below: number | null;
  signal: string;
  confidence: string;
  upside: number | null;
  used: Record<string, number>;
  reasons: string[];
  red_flags: string[];
};

export type Valuation = {
  symbol: string;
  price: number;
  price_as_of: string;
  company_type: string;
  lenses: Lens[];
  implied_growth: Lens;
  result: Blend;
  assumptions: Record<string, unknown> & {
    cost_of_equity: number;
    wacc: number | null;
    growth: number | null;
    beta: number;
    market_cap: number | null;
    eps_ttm: number | null;
    notes: string[];
    market_inputs_as_of: string;
  };
  warnings: string[];
};

export type YearRow = {
  fy_end: string;
  revenue: number | null;
  ebitda: number | null;
  profit: number | null;
  eps: number | null;
  cfo: number | null;
  nii: number | null;
  source: string;
};

export type Company = {
  symbol: string;
  name: string;
  industry: string | null;
  sector_key: string | null;
  valuation: Valuation;
  financials: { years: YearRow[]; quarters: { period_end: string; revenue: number | null; profit: number | null }[] };
};

export type SectorStat = {
  key: string;
  label: string;
  stance: string;
  rank: number;
  of: number;
  rs_3m: number | null;
  rs_6m: number | null;
  vs_200dma: number | null;
  pe: number | null;
  pe_premium: number | null;
};

export type SectorPicture = {
  industry: string | null;
  sector_key: string | null;
  picture: {
    as_of: string;
    sector: SectorStat | null;
    related: { stat: SectorStat; why: string; correlation: number | null; basis: string }[];
    strongest: SectorStat[];
    notes: string[];
  };
};

export type Catalyst = {
  title: string;
  detail: string;
  kind: string;
  direction: "tailwind" | "headwind" | "mixed";
  materiality: number;
  horizon: string;
  date: string | null;
  source_url: string;
  source_name: string;
};

export type Research = {
  symbol: string;
  report: {
    summary: string;
    business: string;
    latest_results: string;
    catalysts: Catalyst[];
    regulation: {
      title: string;
      regulator: string;
      status: string;
      effective_date: string | null;
      direction: string;
      detail: string;
      source_url: string;
    }[];
    risks: { title: string; detail: string; severity: number; source_url: string | null }[];
    events: { date: string | null; event: string }[];
    sector_view: { sector: string; stance: string; reasoning: string; source_urls: string[] };
    bull_case: string;
    bear_case: string;
    data_gaps: string[];
  };
  dropped: Record<string, number>;
  meta: { as_of: string; model: string; duration_ms: number | null; tool_calls?: Record<string, number>; documents_given?: number };
  warnings?: string[];
};

export type ResearchState =
  | { status: "none" }
  | { status: "queued" }
  | { status: "running" }
  | { status: "done"; data: Research; cached?: boolean }
  | { status: "failed"; error: string; kind: string };

export type Resolution = {
  match: { symbol: string; name: string } | null;
  candidates: { symbol: string; name: string; score: number }[];
};

export type SignalSummary = {
  signal: string;
  horizon: string;
  n: number;
  pending: number;
  hit_rate: number | null;
  mean_excess: number | null;
  median_excess: number | null;
};

export type Score = { outcome: string; excess: number | null; stock_return?: number; index_return?: number };

export type JournalEntry = {
  id: number;
  day: string;
  symbol: string;
  price: number;
  signal: string;
  confidence: string;
  mid: number | null;
  upside: number | null;
  scores: Record<string, Score>;
};

export type Journal = { as_of: string; entries: JournalEntry[]; summary: SignalSummary[]; engine_version: string };

export type Backtest = {
  run_at: string;
  engine_version: string;
  start: string;
  end: string;
  universe: string;
  symbols: number;
  limitations: string[];
  summary: {
    observations: number;
    usable?: number;
    excluded?: Record<string, number>;
    base_rate?: Record<string, number | null>;
    by_signal: SignalSummary[];
    upside_vs_return: Record<string, { n: number; spearman: number | null; top_quintile_excess: number | null; bottom_quintile_excess: number | null }>;
  };
};

export type Period = "day" | "week" | "month";
export type Mover = { symbol: string; change: number; close: number; volume: number; turnover: number; series?: string; signal?: string | null; red?: boolean };
export type Overview = {
  as_of: string;
  universe: string;
  names: Record<string, string>;
  meta?: Record<string, { ticker: string; exchange: string; link: string | null }>;
  sectors: Record<Period, { sector: string; index: string; change: number }[]>;
  movers: Record<Period, { best: Mover[]; worst: Mover[] }>;
  trending: { symbol: string; ratio: number; change: number | null; volume: number; avg_volume: number; turnover: number; close?: number; series?: string; signal?: string | null; red?: boolean }[];
  most_traded: { symbol: string; turnover: number; volume: number; close: number; change: number | null; series?: string; signal?: string | null; red?: boolean }[];
  news: { symbol: string; change: number; category: string; text: string; when: string; url: string | null; series?: string; signal?: string | null; red?: boolean }[];
};

export type ScanForecast = {
  target_date: string;
  median: number;
  expected_return: number;
  band80: [number, number];
  p_up: number;
  p_beat_nifty: number;
  results_in_window: boolean;
  lean: string;
};
export type ScanRow = {
  symbol: string;
  name: string;
  price: number;
  change_day: number | null;
  volume: number;
  turnover: number;
  signal: string;
  confidence: string;
  fair_value: number | null;
  upside: number | null;
  red_flags: string[];
  model_notes?: string[];
  valuation_note?: string | null;
  exchange?: "NSE" | "BSE";
  ticker?: string;
  link?: string | null;
  key?: string;
  series?: string;
  company_type: string;
  forecast: Record<string, ScanForecast> | null;
};
export type ScanResult = {
  price_day: string;
  run_at: string;
  complete: boolean;
  universe: string;
  scanned: number;
  total: number;
  errors: Record<string, string>;
  picks: ScanRow[];
  ranked: ScanRow[];
};
export type ScanStatus = {
  running: boolean;
  started?: boolean;
  progress: { price_day?: string; done?: number; total?: number; current?: string; error?: string };
  latest: ScanResult | null;
  partial?: ScanResult | null;
};

export type Gem = {
  key: string;
  symbol: string;
  ticker: string;
  name: string;
  link: string | null;
  exchange: string;
  series: string;
  price: number;
  volume: number;
  turnover: number;
  capacity: number;
  p_gain: number;
  p_crash: number;
  ret_21: number | null;
  ret_63: number | null;
  from_high: number | null;
  vol_surge: number | null;
  circuits_60: number | null;
  signal: string | null;
  red_flags: string[];
  insider_buy_90?: number | null;
  insider_sell_90?: number | null;
  promoter_buys_90?: number | null;
  orders_90?: number | null;
  catalysts?: GemCatalyst[] | null;
  earnings?: Earnings | null;
  chatter?: Chatter | null;
};
export type GemCatalyst = {
  kind: "insider_buy" | "insider_sell" | "order";
  filed: string;
  value: number | null;
  promoter: boolean;
  text: string;
  url: string | null;
};
export type Earnings = {
  period_end: string;
  profit_yoy: number | null;
  profit_yoy_before: number | null;
  revenue_yoy: number | null;
  accelerating: boolean;
};
export type Chatter = {
  as_of: string;
  sentiment: "bullish" | "bearish" | "neutral" | "mixed" | "none";
  mentions_14d: number;
  summary: string;
  posts: { url: string; handle: string; followers?: number | null; gist: string }[];
  pump_signals: string[];
};
type GemStats = { n: number; hit_rate: number; crash_rate: number; mean_after_tax: number; median_after_tax: number };
export type Gems = {
  as_of?: string;
  gain_bar?: number;
  crash_bar?: number;
  tested_on?: string;
  missing?: boolean;
  test?: {
    months?: number;
    picks?: GemStats;
    everything?: GemStats;
    liquid_picks?: GemStats;
    liquid_everything?: GemStats;
    months_picks_hit_20pct_after_tax?: number;
  };
  recipe?: string;
  catalysts_from?: string | null;
  validation?: Record<string, { picks: GemStats; everything: GemStats }> | null;
  chatter_limit_hit?: string | null;
  rows: Gem[];
};

export type PaperRules = {
  name: string;
  max_open: number;
  min_odds: number;
  sizing: string;
  max_weight: number;
  buys_per_day: number;
  target: number | null;
  trail: number | null;
  stop: number | null;
  max_days: number;
};
type Named = { key: string; ticker: string; name: string; link: string | null };
type Money = { pnl: number; costs: number; tax: number; pat: number };
export type PaperTrade = Named &
  Money & {
    buy_signal: string;
    buy_day: string;
    buy_price: number;
    sell_signal: string;
    sell_day: string;
    sell_price: number;
    reason: string;
    held: number;
    gross: number;
    size: number;
    volume: number | null;
    buy_sessions: number;
    sell_sessions: number;
    p_gain: number;
    p_crash: number;
    turnover: number;
  };
export type PaperPosition = Named &
  Money & {
    buy_signal: string;
    buy_day: string | null;
    buy_price: number | null;
    last_price: number | null;
    last_day: string;
    held: number;
    gross: number | null;
    size: number;
    value: number;
    weight: number | null;
    volume: number | null;
    change: number | null;
    p_gain: number;
    p_crash: number;
    turnover: number;
    sell_call: string | null;
    sell_signal: string | null;
    status: string;
    target: number;
    sold_value: number;
  };
export type PaperQuarter = {
  quarter: string;
  from: string;
  to: string;
  start: number;
  end: number;
  growth: number;
  met: boolean;
  partial: boolean;
};
export type PaperSummary = {
  trades: number;
  won: number;
  reached_target: number;
  crashed: number;
  avg_gross: number | null;
  median_gross: number | null;
  avg_held: number | null;
  capital: number;
  equity: number;
  cash: number;
  invested: number;
  growth: number;
  gross_pnl: number;
  costs: number;
  tax: number;
  pat: number;
  after_tax_equity: number;
  max_drawdown: number;
  quarters: PaperQuarter[];
  quarters_met: number;
  quarters_full: number;
  from: string | null;
  to: string | null;
  tax_by_fy: Record<string, number>;
};
export type PaperBook = {
  rules: PaperRules;
  rules_text: string;
  started: string | null;
  last_day: string | null;
  open: PaperPosition[];
  buy_calls: (Named & {
    signal_day: string;
    p_gain: number;
    p_crash: number;
    turnover: number;
    planned_size: number;
    days_to_fill: number | null;
    signal_price: number | null;
    signal_volume: number | null;
    signal_change: number | null;
  })[];
  closed: PaperTrade[];
  missed: number;
  curve: [string, number][];
  summary: PaperSummary;
  target_quarter: number;
};
export type Paper = {
  missing?: boolean;
  live: PaperBook | null;
  backtest:
    | (PaperBook & {
        tested_from: string;
        model_fitted_to: string;
        recipe: string;
        rule_choice: { rules: string; trades: number; growth_after_tax: number; quarters_met: number; max_drawdown: number }[];
      })
    | null;
};

export type HorizonForecast = {
  horizon: string;
  days: number;
  median: number;
  band50: [number, number];
  band80: [number, number];
  p_up: number;
  p_beat_nifty: number;
  expected_excess: number;
  results_in_window: boolean;
  target_date: string;
  lean: string;
};

export type ForecastTest = {
  n: number;
  dates?: number;
  rank_ic?: number | null;
  rank_ic_t?: number | null;
  top_minus_bottom?: number | null;
  direction_right?: number;
  base_rate_beat_nifty?: number;
  coverage_80?: number;
};

export type Forecast =
  | { status: "not_fitted" | "no_data"; error: string }
  | {
      status: "ok";
      price: number;
      price_as_of: string;
      horizons: HorizonForecast[];
      inputs: { mom_12_1: number; rev_1m: number; surprise: number | null; value: number | null; next_results_est: string | null };
      model: { fitted_on: string; tested_on: string; test: Record<string, ForecastTest>; has_edge: Record<string, boolean> };
    };

export type Sentiment = {
  symbol: string;
  report: {
    overall: "bullish" | "neutral" | "bearish" | "mixed";
    score: number;
    summary: string;
    volume: string;
    volume_note: string;
    themes: { theme: string; stance: string; detail: string; post_urls: string[] }[];
    notable_posts: { url: string; author: string; author_type: string; stance: string; summary: string }[];
    pump_risk: { level: "low" | "medium" | "high"; signals: string[] };
    data_gaps: string[];
  };
  meta: { as_of: string; posts_fetched: number; cost_usd: number; month_spend_usd?: number; window_days: number };
};

export type SentimentState =
  | { status: "disabled"; error: string }
  | { status: "none" }
  | { status: "queued" }
  | { status: "running" }
  | { status: "done"; data: Sentiment; cached?: boolean }
  | { status: "failed"; error: string; kind: string };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { cache: "no-store", ...init });
  } catch {
    throw new ApiError(0, "Can't reach the research server. Start it with: uv run python scripts/run_api.py");
  }
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* keep the status line */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

// Hosted site (Cloudflare Pages): no Python server. Data comes from files the daily scan
// exports (public/data); research goes to a Cloudflare function at the same URL as the live API.
export const STATIC = process.env.NEXT_PUBLIC_STATIC === "1";

type IndexRow = { s: string; t: string; n: string; x: string };
type StaticCompany = Company & { forecast: Forecast; exchange?: string; ticker?: string; link?: string | null };

let indexLoad: Promise<IndexRow[]> | null = null;
const companyLoads = new Map<string, Promise<StaticCompany>>();

function staticIndex(): Promise<IndexRow[]> {
  indexLoad ??= call<IndexRow[]>("/data/index.json");
  return indexLoad;
}

function staticCompany(s: string): Promise<StaticCompany> {
  let p = companyLoads.get(s);
  if (!p) {
    p = call<StaticCompany>(`/data/c/${encodeURIComponent(s)}.json`).catch((e) => {
      companyLoads.delete(s);
      if (e instanceof ApiError && e.status === 404) {
        throw new ApiError(404, `${s} is not in today's scan, or it could not be valued`);
      }
      throw e;
    });
    companyLoads.set(s, p);
  }
  return p;
}

async function staticResolve(q: string): Promise<Resolution> {
  const idx = await staticIndex();
  const query = q.trim().toUpperCase();
  const exact = idx.find((r) => r.s.toUpperCase() === query || r.t.toUpperCase() === query);
  if (exact) return { match: { symbol: exact.s, name: exact.n }, candidates: [] };
  const words = query.split(/\s+/).filter(Boolean);
  const candidates = idx
    .map((r) => {
      const hay = `${r.t} ${r.n}`.toUpperCase();
      const hits = words.filter((w) => hay.includes(w)).length;
      const score = hits / Math.max(words.length, 1) + (r.t.toUpperCase().startsWith(query) ? 0.5 : 0);
      return { symbol: r.s, name: `${r.n}${r.x === "BSE" ? " (BSE)" : ""}`, score };
    })
    .filter((c) => c.score >= 1)
    .sort((a, b) => b.score - a.score)
    .slice(0, 8);
  return { match: candidates.length === 1 ? { symbol: candidates[0].symbol, name: candidates[0].name } : null, candidates };
}

const staticApi = {
  resolve: staticResolve,
  company: (s: string) => staticCompany(s) as Promise<Company>,
  sector: async (s: string) => {
    const c = await staticCompany(s);
    const p = await call<{ picture: SectorPicture["picture"] }>(`/data/sector/${c.sector_key ?? "none"}.json`);
    return { industry: c.industry, sector_key: c.sector_key, picture: p.picture };
  },
  sectors: () => call<{ as_of: string; sectors: SectorStat[] }>("/data/sectors.json"),
  overview: () => call<Overview>("/data/overview.json"),
  gems: () => call<Gems>("/data/gems.json"),
  paper: () => call<Paper>("/data/paper.json"),
  scan: () => call<ScanStatus>("/data/scan.json"),
  forecast: async (s: string) => (await staticCompany(s)).forecast,
  sentiment: async (): Promise<SentimentState> => ({ status: "disabled", error: "X sentiment is not set up on the hosted site" }),
  journal: async (): Promise<Journal> => ({ as_of: "", entries: [], summary: [], engine_version: "" }),
  backtest: () => call<Backtest>("/data/backtest.json"),
};

export const api = {
  resolve: (q: string) => call<Resolution>(`/api/resolve?q=${encodeURIComponent(q)}`),
  company: (s: string) => call<Company>(`/api/company/${encodeURIComponent(s)}`),
  prices: (s: string, period = "1y") =>
    call<{ points: { date: string; close: number }[] }>(`/api/company/${encodeURIComponent(s)}/prices?period=${period}`),
  sector: (s: string) => call<SectorPicture>(`/api/company/${encodeURIComponent(s)}/sector`),
  sectors: () => call<{ as_of: string; sectors: SectorStat[] }>(`/api/sectors`),
  overview: () => call<Overview>(`/api/overview`),
  gems: () => call<Gems>(`/api/gems`),
  paper: () => call<Paper>(`/api/paper`),
  scan: () => call<ScanStatus>(`/api/scan`),
  startScan: () => call<ScanStatus>(`/api/scan`, { method: "POST", headers: { "X-Equity-Desk": "1" } }),
  forecast: (s: string) => call<Forecast>(`/api/company/${encodeURIComponent(s)}/forecast`),
  sentiment: (s: string) => call<SentimentState>(`/api/company/${encodeURIComponent(s)}/sentiment`),
  startSentiment: (s: string, force = false) =>
    call<SentimentState>(`/api/company/${encodeURIComponent(s)}/sentiment${force ? "?force=true" : ""}`, {
      method: "POST",
      headers: { "X-Equity-Desk": "1" },
    }),
  journal: () => call<Journal>(`/api/journal`),
  backtest: () => call<Backtest>(`/api/backtest`),
  research: (s: string) => call<ResearchState>(`/api/company/${encodeURIComponent(s)}/research`),
  // The custom header lets the API refuse cross-site requests (see backend app/api.py).
  startResearch: (s: string, force = false) =>
    call<ResearchState>(`/api/company/${encodeURIComponent(s)}/research${force ? "?force=true" : ""}`, {
      method: "POST",
      headers: { "X-Equity-Desk": "1" },
    }),
};
if (STATIC) Object.assign(api, staticApi);

