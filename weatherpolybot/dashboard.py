"""
WeatherPolyBot Dashboard
Run:  streamlit run weatherpolybot/dashboard.py
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="WeatherPolyBot", page_icon="W", layout="wide",
                   initial_sidebar_state="collapsed")

from weatherpolybot.analysis.edge import calculate_edge, calculate_multimodel_probability, suggested_side
from weatherpolybot.analysis.parser import parse_weather_market, ParsedCondition
from weatherpolybot.analysis.sizing import kelly_fraction, position_size
from weatherpolybot.config import load_config
from weatherpolybot.polymarket.gamma import GammaClient
from weatherpolybot.polymarket.models import Market
from weatherpolybot.weather.openmeteo_ensemble import fetch_ensemble_forecasts, get_forecast_for_date

settings = load_config()

# Persistent cache file
CACHE_FILE = Path(__file__).parent.parent / ".cache" / "dashboard_data.json"
CACHE_MAX_AGE = 3600  # 1 hour


# ---------------------------------------------------------------------------
# Disk persistence
# ---------------------------------------------------------------------------
def _save_cache(opps: list[dict], unparseable_qs: list[str], n_locations: int):
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for o in opps:
        m = o["market"]
        c = o["condition"]
        rows.append({
            "question": m.question, "slug": m.slug, "condition_id": m.condition_id,
            "id": m.id, "volume": m.volume, "liquidity": m.liquidity,
            "outcome_prices": m.outcome_prices,
            "location": c.location, "lat": c.lat, "lng": c.lng,
            "metric": c.metric, "threshold": c.threshold,
            "threshold_high": c.threshold_high,
            "comparison": c.comparison, "unit": c.unit,
            "target_date": c.target_date.isoformat() if c.target_date else None,
            "model_prob": o["model_prob"], "market_prob": o["market_prob"],
            "edge": o["edge"], "abs_edge": o["abs_edge"],
            "side": o["side"], "kelly": o["kelly"],
            "fc_detail": o["fc_detail"],
        })
    data = {
        "updated": datetime.utcnow().isoformat(),
        "n_locations": n_locations,
        "opportunities": rows,
        "unparseable": unparseable_qs,
    }
    CACHE_FILE.write_text(json.dumps(data, indent=2))


def _load_cache():
    """Load from disk. Returns (opps, unparseable, n_locations, age_minutes) or None."""
    if not CACHE_FILE.exists():
        return None
    try:
        data = json.loads(CACHE_FILE.read_text())
        updated = datetime.fromisoformat(data["updated"])
        age = (datetime.utcnow() - updated).total_seconds()
        age_min = int(age / 60)

        from datetime import date as _date
        opps = []
        for r in data["opportunities"]:
            m = Market(
                id=r["id"], question=r["question"], slug=r.get("slug", ""),
                condition_id=r.get("condition_id", ""),
                outcome_prices=r.get("outcome_prices", []),
                volume=r.get("volume", 0), liquidity=r.get("liquidity", 0),
            )
            td = _date.fromisoformat(r["target_date"]) if r.get("target_date") else None
            c = ParsedCondition(
                location=r["location"], lat=r["lat"], lng=r["lng"],
                metric=r["metric"], threshold=r.get("threshold"),
                threshold_high=r.get("threshold_high"),
                comparison=r["comparison"], unit=r["unit"],
                target_date=td,
            )
            opps.append({
                "market": m, "condition": c,
                "model_prob": r["model_prob"], "market_prob": r["market_prob"],
                "edge": r["edge"], "abs_edge": r["abs_edge"],
                "side": r["side"], "kelly": r["kelly"],
                "fc_detail": r.get("fc_detail", ""),
            })
        return opps, data.get("unparseable", []), data.get("n_locations", 0), age_min
    except Exception:
        return None


# ---------------------------------------------------------------------------
# CSS
# ---------------------------------------------------------------------------
st.markdown("""
<style>
    .block-container { padding-top: 1.5rem; max-width: 960px; }
    [data-testid="stHeader"] { display: none; }
    #MainMenu, footer, header { visibility: hidden; }
    .page-title { font-size: 1.4rem; font-weight: 700; color: #111; margin-bottom: 0.1rem; }
    .page-sub { color: #999; font-size: 0.8rem; margin-bottom: 1.2rem; }
    .kpi-row { display: flex; gap: 0.75rem; margin-bottom: 1.2rem; }
    .kpi { flex: 1; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0.8rem 1rem; background: #fff; }
    .kpi-label { font-size: 0.65rem; color: #999; text-transform: uppercase; letter-spacing: 0.05em; }
    .kpi-val { font-size: 1.4rem; font-weight: 700; color: #111; }
    .kpi-hint { font-size: 0.65rem; color: #bbb; }
    .scan-bar {
        background: #f7f7f7; border: 1px solid #eee; border-radius: 6px;
        padding: 0.6rem 1rem; margin-bottom: 1rem; font-size: 0.8rem; color: #888;
    }
</style>
""", unsafe_allow_html=True)

CARD_CSS = """
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: transparent; color: #333; }
.card { border: 1px solid #e5e5e5; border-radius: 10px; padding: 1rem 1.25rem; margin-bottom: 0.6rem; background: #fff; }
.card:hover { border-color: #ccc; }
.card-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 0.75rem; margin-bottom: 0.7rem; }
.card-q { font-size: 0.85rem; font-weight: 600; color: #222; line-height: 1.4; }
.card-link { color: #222; text-decoration: none; }
.card-link:hover { color: #4a90d9; text-decoration: underline; }
.pill { padding: 2px 10px; border-radius: 4px; font-weight: 700; font-size: 0.7rem; white-space: nowrap; }
.pill-yes { background: #e6f7ef; color: #1a7f4b; }
.pill-no  { background: #fde8e8; color: #c0392b; }
.prob-section { margin-bottom: 0.7rem; }
.prob-row { display: flex; align-items: center; gap: 8px; margin: 4px 0; }
.prob-lbl { width: 52px; font-size: 0.7rem; color: #999; text-align: right; flex-shrink: 0; }
.prob-track { flex: 1; height: 18px; background: #f5f5f5; border-radius: 4px; overflow: hidden; }
.prob-fill-mkt { height: 100%; background: #d0d0d0; border-radius: 4px; }
.prob-fill-mdl { height: 100%; background: #4a90d9; border-radius: 4px; }
.prob-val { width: 40px; font-size: 0.8rem; font-weight: 600; color: #888; flex-shrink: 0; text-align: right; }
.prob-val-mdl { color: #4a90d9; }
.edge-row { display: flex; align-items: baseline; gap: 6px; margin-bottom: 0.65rem; font-size: 0.8rem; }
.edge-val { font-weight: 700; font-size: 0.95rem; }
.edge-pos { color: #1a7f4b; }
.edge-neg { color: #c0392b; }
.edge-lbl { color: #aaa; font-size: 0.7rem; }
.sep { color: #ddd; }
.details { display: flex; flex-wrap: wrap; gap: 0.2rem 1rem; padding-top: 0.55rem; border-top: 1px solid #f0f0f0; }
.det { font-size: 0.7rem; color: #aaa; }
.det b { color: #666; font-weight: 600; }
"""


# ---------------------------------------------------------------------------
# Header + controls
# ---------------------------------------------------------------------------
st.markdown('<div class="page-title">WeatherPolyBot</div>', unsafe_allow_html=True)
st.markdown('<div class="page-sub">Polymarket weather odds vs multi-model ensemble forecasts (ECMWF, GFS, ICON, GEM)</div>', unsafe_allow_html=True)

c1, c2, c3, c4, c5 = st.columns([1.5, 1, 1, 1, 1])
with c1:
    min_edge_pct = st.slider("Min Edge %", 0, 30, 5, 1, label_visibility="collapsed", help="Minimum edge")
with c2:
    min_liq = st.number_input("Min Liq $", min_value=0, value=0, step=25, label_visibility="collapsed")
with c3:
    tradeable_only = st.toggle("Tradeable", value=False, help="$0.05-$0.95 only")
with c4:
    sort_by = st.selectbox("Sort", ["Edge", "Liquidity", "Volume"], label_visibility="collapsed")
with c5:
    refresh = st.button("Refresh", type="primary", use_container_width=True)

min_edge = min_edge_pct / 100.0
bankroll = settings.bankroll


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _model_prob(cond):
    if not cond.target_date:
        return None, None
    fc = get_forecast_for_date(cond.lat, cond.lng, cond.target_date)
    if not fc:
        return None, None
    p = calculate_multimodel_probability(fc, cond)
    return (p, fc) if p is not None else (None, None)


def _fc_str(cond, fc):
    if not fc:
        return ""
    if cond.metric in ("temperature_high", "temperature"):
        vals = fc.temp_max_f if cond.unit == "F" else fc.temp_max_c
        u = "F" if cond.unit == "F" else "C"
    elif cond.metric == "temperature_low":
        vals = fc.temp_min_f if cond.unit == "F" else fc.temp_min_c
        u = "F" if cond.unit == "F" else "C"
    elif cond.metric in ("precipitation", "snowfall"):
        vals = fc.precip_sum_mm
        u = "mm"
    else:
        return ""
    if not vals:
        return ""
    mean = sum(vals) / len(vals)
    return f"{mean:.0f}{u} ({min(vals):.0f}-{max(vals):.0f}, {len(vals)}m)"


def render_card(opp):
    m = opp["market"]
    cond = opp["condition"]
    mp = opp["market_prob"]
    mdl = opp["model_prob"]
    edge = opp["edge"]
    side = opp["side"]
    kf = opp["kelly"]
    size = position_size(kf, bankroll, settings.max_position_fraction)
    fc = opp["fc_detail"]
    ec = "edge-pos" if edge > 0 else "edge-neg"
    sc = "pill-yes" if side == "YES" else "pill-no"
    liq = m.liquidity
    vol = m.volume
    liq_s = f"${liq:,.0f}" if liq < 10_000 else f"${liq/1000:.0f}k"
    vol_s = f"${vol:,.0f}" if vol < 10_000 else f"${vol/1000:.0f}k"
    dt = cond.target_date.strftime("%b %d") if cond.target_date else ""
    loc = cond.location.title()
    fc_html = f'<div class="det">Forecast <b>{fc}</b></div>' if fc else ""
    url = m.url
    return f"""<div class="card">
  <div class="card-top">
    <div class="card-q"><a href="{url}" target="_top" class="card-link">{m.question} &#8599;</a></div>
    <span class="pill {sc}">{side}</span>
  </div>
  <div class="prob-section">
    <div class="prob-row">
      <div class="prob-lbl">Market</div>
      <div class="prob-track"><div class="prob-fill-mkt" style="width:{max(mp*100,1):.0f}%"></div></div>
      <div class="prob-val">{mp*100:.0f}%</div>
    </div>
    <div class="prob-row">
      <div class="prob-lbl">Model</div>
      <div class="prob-track"><div class="prob-fill-mdl" style="width:{max(mdl*100,1):.0f}%"></div></div>
      <div class="prob-val prob-val-mdl">{mdl*100:.0f}%</div>
    </div>
  </div>
  <div class="edge-row">
    <span class="edge-lbl">Edge</span>
    <span class="edge-val {ec}">{edge:+.1%}</span>
    <span class="sep">|</span>
    <span class="edge-lbl">Bet</span>
    <span style="font-weight:600;color:#333">${size:.2f}</span>
  </div>
  <div class="details">
    <div class="det"><b>{loc}</b> {dt}</div>
    <div class="det">Liq <b>{liq_s}</b></div>
    <div class="det">Vol <b>{vol_s}</b></div>
    {fc_html}
  </div>
</div>"""


def render_results(all_opps, n_locations, unparseable_qs, age_str=""):
    """Render KPIs + cards from opportunity list."""
    filtered = [o for o in all_opps if o["abs_edge"] >= min_edge]
    if tradeable_only:
        filtered = [o for o in filtered if 0.05 <= o["market_prob"] <= 0.95 and o["market"].liquidity >= min_liq]
    elif min_liq > 0:
        filtered = [o for o in filtered if o["market"].liquidity >= min_liq]

    if sort_by == "Liquidity":
        filtered.sort(key=lambda x: x["market"].liquidity, reverse=True)
    elif sort_by == "Volume":
        filtered.sort(key=lambda x: x["market"].volume, reverse=True)
    else:
        filtered.sort(key=lambda x: x["abs_edge"], reverse=True)

    avg_e = sum(o["abs_edge"] for o in filtered) / len(filtered) * 100 if filtered else 0
    best_e = max((o["abs_edge"] for o in filtered), default=0) * 100
    yes_n = sum(1 for o in filtered if o["side"] == "YES")

    hint = f"{n_locations} locations"
    if age_str:
        hint += f" &middot; {age_str}"

    st.markdown(
        f'<div class="kpi-row">'
        f'<div class="kpi"><div class="kpi-label">Markets</div><div class="kpi-val">{len(all_opps)}</div><div class="kpi-hint">{hint}</div></div>'
        f'<div class="kpi"><div class="kpi-label">Opportunities</div><div class="kpi-val">{len(filtered)}</div><div class="kpi-hint">{yes_n} YES / {len(filtered)-yes_n} NO</div></div>'
        f'<div class="kpi"><div class="kpi-label">Avg Edge</div><div class="kpi-val">{avg_e:.1f}%</div></div>'
        f'<div class="kpi"><div class="kpi-label">Best Edge</div><div class="kpi-val">{best_e:.1f}%</div></div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if not filtered:
        st.info(f"No opportunities with edge >= {min_edge_pct}%.")
    else:
        html = "\n".join(render_card(o) for o in filtered)
        full = f"<html><head><base target='_top'><style>{CARD_CSS}</style></head><body>{html}</body></html>"
        components.html(full, height=min(len(filtered) * 190 + 20, 12000), scrolling=True)

    if unparseable_qs:
        with st.expander(f"{len(unparseable_qs)} unparseable markets"):
            for q in unparseable_qs:
                st.caption(q[:120])


# ---------------------------------------------------------------------------
# Main logic: load from cache or scan
# ---------------------------------------------------------------------------
cached = _load_cache()
need_scan = refresh or cached is None

if not need_scan:
    # Show cached data instantly
    opps, unp_qs, n_locs, age_min = cached
    if age_min < 60:
        age_str = f"updated {age_min}m ago"
    else:
        age_str = f"updated {age_min // 60}h {age_min % 60}m ago"
    render_results(opps, n_locs, unp_qs, age_str)

else:
    # Run a fresh scan with live progress + live cards
    status = st.empty()
    stats_ph = st.empty()
    cards_ph = st.empty()

    status.markdown('<div class="scan-bar">Fetching weather markets from Polymarket...</div>', unsafe_allow_html=True)

    gamma = GammaClient()
    weather_markets = gamma.get_weather_markets()
    if not weather_markets:
        status.warning("No active weather markets found.")
        st.stop()

    parsed, unp_markets = [], []
    for m in weather_markets:
        c = parse_weather_market(m.question, m.description)
        if c:
            parsed.append((m, c))
        else:
            unp_markets.append(m)

    locs = {}
    for m, c in parsed:
        k = (round(c.lat, 2), round(c.lng, 2))
        locs.setdefault(k, []).append((m, c))

    n_locations = len(locs)
    all_opps = []

    for i, ((lat, lng), mcs) in enumerate(locs.items()):
        city = mcs[0][1].location.title()
        status.markdown(
            f'<div class="scan-bar">Scanning {i+1}/{len(locs)} — {city} — {len(all_opps)} opportunities found</div>',
            unsafe_allow_html=True,
        )

        fetch_ensemble_forecasts(lat, lng)

        for m, cond in mcs:
            prob, fc = _model_prob(cond)
            if prob is None:
                unp_markets.append(m)
                continue
            mp = m.yes_price
            edge = calculate_edge(prob, mp)
            all_opps.append({
                "market": m, "condition": cond,
                "model_prob": prob, "market_prob": mp,
                "edge": edge, "abs_edge": abs(edge),
                "side": suggested_side(edge),
                "kelly": kelly_fraction(prob, mp, settings.kelly_multiplier),
                "fc_detail": _fc_str(cond, fc),
            })

        # Live stats + live cards update after each location
        if all_opps:
            above = [o for o in all_opps if o["abs_edge"] >= min_edge]
            avg_e = sum(o["abs_edge"] for o in above) / len(above) * 100 if above else 0
            best_e = max((o["abs_edge"] for o in above), default=0) * 100
            stats_ph.markdown(
                f'<div class="kpi-row">'
                f'<div class="kpi"><div class="kpi-label">Scanned</div><div class="kpi-val">{len(all_opps)}</div><div class="kpi-hint">of {len(parsed)}</div></div>'
                f'<div class="kpi"><div class="kpi-label">With Edge</div><div class="kpi-val">{len(above)}</div><div class="kpi-hint">&ge; {min_edge_pct}%</div></div>'
                f'<div class="kpi"><div class="kpi-label">Avg Edge</div><div class="kpi-val">{avg_e:.1f}%</div></div>'
                f'<div class="kpi"><div class="kpi-label">Best</div><div class="kpi-val">{best_e:.1f}%</div></div>'
                f'</div>',
                unsafe_allow_html=True,
            )

            # Show cards found so far (sorted by edge, filtered)
            showing = sorted(above, key=lambda x: x["abs_edge"], reverse=True)[:30]
            if showing:
                live_html = "\n".join(render_card(o) for o in showing)
                full = f"<html><head><base target='_top'><style>{CARD_CSS}</style></head><body>{live_html}</body></html>"
                with cards_ph.container():
                    components.html(full, height=min(len(showing) * 190 + 20, 6000), scrolling=True)

        if i < len(locs) - 1:
            time.sleep(2.0)  # Respect Open-Meteo rate limits

    # Save to disk
    unp_qs = [m.question for m in unp_markets]
    _save_cache(all_opps, unp_qs, n_locations)

    # Final render
    status.markdown(
        f'<div class="scan-bar">Scan complete — {len(all_opps)} markets analysed across {n_locations} locations</div>',
        unsafe_allow_html=True,
    )
    stats_ph.empty()
    cards_ph.empty()
    render_results(all_opps, n_locations, unp_qs, "just updated")
