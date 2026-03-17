from __future__ import annotations

import logging

import click
from rich.console import Console
from rich.table import Table

from weatherpolybot.config import load_config

console = Console()
logger = logging.getLogger(__name__)


def _get_model_probability(condition):
    """
    Get model probability using Open-Meteo multi-model ensembles.
    140+ members across ECMWF, GFS, ICON, GEM — no API key needed.
    """
    from weatherpolybot.analysis.edge import calculate_multimodel_probability
    from weatherpolybot.weather.openmeteo_ensemble import get_forecast_for_date

    if not condition.target_date:
        return None, "N/A"

    forecast = get_forecast_for_date(condition.lat, condition.lng, condition.target_date)
    if not forecast:
        return None, "N/A"

    prob = calculate_multimodel_probability(forecast, condition)
    if prob is not None:
        n = forecast.n_members
        models = len(forecast.models_used)
        return prob, f"{n}m/{models}mod"

    return None, "N/A"


@click.group()
@click.option("--verbose", "-v", is_flag=True, help="Enable verbose logging")
@click.pass_context
def cli(ctx, verbose: bool):
    """WeatherPolyBot - Find edge in Polymarket weather bets using multi-model ensembles."""
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config()
    if verbose:
        logging.basicConfig(level=logging.DEBUG)


@cli.command()
@click.pass_context
def markets(ctx):
    """List all active weather markets on Polymarket."""
    from weatherpolybot.polymarket.gamma import GammaClient

    console.print("[bold]Fetching weather markets from Polymarket...[/bold]")
    gamma = GammaClient()
    weather_markets = gamma.get_weather_markets()

    if not weather_markets:
        console.print("[yellow]No active weather markets found.[/yellow]")
        return

    table = Table(title=f"Active Weather Markets ({len(weather_markets)})")
    table.add_column("Question", style="cyan", max_width=60)
    table.add_column("YES", justify="right", style="green")
    table.add_column("NO", justify="right", style="red")
    table.add_column("Volume", justify="right")
    table.add_column("Liquidity", justify="right")
    table.add_column("End Date", justify="right")

    for m in sorted(weather_markets, key=lambda x: x.volume, reverse=True):
        end_str = m.end_date.strftime("%Y-%m-%d") if m.end_date else "N/A"
        table.add_row(
            m.question[:60],
            f"${m.yes_price:.2f}",
            f"${m.no_price:.2f}",
            f"${m.volume:,.0f}",
            f"${m.liquidity:,.0f}",
            end_str,
        )

    console.print(table)


@cli.command()
@click.option("--location", "-l", required=True, help="City name (e.g., NYC, Miami)")
@click.option("--days", "-d", default=7, help="Number of days to forecast")
@click.pass_context
def forecast(ctx, location: str, days: int):
    """Show multi-model ensemble forecast for a location."""
    from weatherpolybot.utils.geo import geocode
    from weatherpolybot.weather.openmeteo_ensemble import fetch_ensemble_forecasts

    coords = geocode(location)
    if not coords:
        console.print(f"[red]Unknown location: {location}[/red]")
        return

    lat, lng = coords
    console.print(f"[bold]Ensemble Forecast for {location} ({lat}, {lng})[/bold]")
    console.print("[dim]Source: Open-Meteo (ECMWF + GFS + ICON + GEM ensembles)[/dim]\n")

    forecasts = fetch_ensemble_forecasts(lat, lng, forecast_days=days)

    table = Table(title=f"{location} - Multi-Model Ensemble Forecast")
    table.add_column("Date")
    table.add_column("Members", justify="right")
    table.add_column("High °F", justify="right", style="red")
    table.add_column("Low °F", justify="right", style="blue")
    table.add_column("Spread", justify="right", style="dim")
    table.add_column("P(rain)", justify="right", style="cyan")

    for date_str, f in sorted(forecasts.items()):
        highs = f.temp_max_f
        lows = f.temp_min_f
        if not highs:
            continue

        mean_hi = sum(highs) / len(highs)
        mean_lo = sum(lows) / len(lows) if lows else 0
        spread = max(highs) - min(highs)
        p_rain = f.prob_precip()

        table.add_row(
            date_str,
            str(f.n_members),
            f"{mean_hi:.0f}",
            f"{mean_lo:.0f}",
            f"±{spread/2:.0f}°",
            f"{p_rain * 100:.0f}%",
        )

    console.print(table)


@cli.command()
@click.option("--min-edge", "-e", default=None, type=float, help="Minimum edge threshold")
@click.option("--min-liquidity", default=50.0, type=float, help="Min liquidity in USD (default: $50)")
@click.option("--tradeable-only", is_flag=True, help="Only show markets priced $0.05-$0.95 with liquidity")
@click.option("--show-all", is_flag=True, help="Show all markets including unparseable ones")
@click.pass_context
def scan(ctx, min_edge: float | None, min_liquidity: float, tradeable_only: bool, show_all: bool):
    """Scan weather markets and find opportunities with edge."""
    from weatherpolybot.analysis.edge import calculate_edge, suggested_side
    from weatherpolybot.analysis.parser import parse_weather_market
    from weatherpolybot.analysis.sizing import kelly_fraction, position_size
    from weatherpolybot.polymarket.gamma import GammaClient

    settings = ctx.obj["config"]
    edge_threshold = min_edge if min_edge is not None else settings.min_edge_threshold

    console.print("[bold]Scanning Polymarket weather markets...[/bold]")
    console.print("[dim]Forecast: Open-Meteo multi-model ensembles (ECMWF + GFS + ICON + GEM)[/dim]\n")

    gamma = GammaClient()
    weather_markets = gamma.get_weather_markets()
    if not weather_markets:
        console.print("[yellow]No active weather markets found.[/yellow]")
        return

    console.print(f"Found {len(weather_markets)} weather markets. Analyzing...\n")

    # Pre-fetch forecasts for all unique locations to minimize API calls
    from weatherpolybot.weather.openmeteo_ensemble import fetch_ensemble_forecasts
    import time

    parsed_markets = []
    unparseable = []

    for market in weather_markets:
        condition = parse_weather_market(market.question, market.description)
        if condition:
            parsed_markets.append((market, condition))
        else:
            unparseable.append(market)

    # Collect unique locations
    unique_locs = set()
    for _, cond in parsed_markets:
        unique_locs.add((round(cond.lat, 2), round(cond.lng, 2)))

    console.print(f"Parsed {len(parsed_markets)} markets across {len(unique_locs)} locations. Fetching forecasts...\n")

    # Pre-fetch all locations (one API call per unique city)
    for i, (lat, lng) in enumerate(unique_locs):
        fetch_ensemble_forecasts(lat, lng)
        if (i + 1) % 10 == 0:
            console.print(f"[dim]  ...fetched {i + 1}/{len(unique_locs)} locations[/dim]")
        time.sleep(0.6)  # Respect Open-Meteo rate limits

    console.print("[dim]  Forecasts cached. Computing edge...[/dim]\n")

    opportunities = []

    for market, condition in parsed_markets:
        model_prob, source = _get_model_probability(condition)
        if model_prob is None:
            unparseable.append(market)
            continue

        market_prob = market.yes_price
        edge = calculate_edge(model_prob, market_prob)
        side = suggested_side(edge)
        kf = kelly_fraction(model_prob, market_prob, settings.kelly_multiplier)
        size = position_size(kf, settings.bankroll, settings.max_position_fraction)

        opportunities.append({
            "market": market,
            "condition": condition,
            "model_prob": model_prob,
            "market_prob": market_prob,
            "edge": edge,
            "side": side,
            "kelly": kf,
            "size": size,
            "source": source,
        })

    # Sort by absolute edge
    opportunities.sort(key=lambda x: abs(x["edge"]), reverse=True)

    # Apply filters
    strong = [o for o in opportunities if abs(o["edge"]) >= edge_threshold]

    if tradeable_only:
        strong = [
            o for o in strong
            if 0.05 <= o["market_prob"] <= 0.95
            and o["market"].liquidity >= min_liquidity
        ]
    elif min_liquidity > 0:
        strong = [
            o for o in strong
            if o["market"].liquidity >= min_liquidity
        ]

    filter_desc = f"edge >= {edge_threshold*100:.0f}%"
    if tradeable_only:
        filter_desc += f", tradeable, liq >= ${min_liquidity:.0f}"
    table = Table(title=f"Opportunities ({filter_desc})")
    table.add_column("Market", style="cyan", max_width=45)
    table.add_column("Mkt", justify="right")
    table.add_column("Model", justify="right")
    table.add_column("Edge", justify="right")
    table.add_column("Side", justify="center")
    table.add_column("Kelly", justify="right")
    table.add_column("Size", justify="right")
    table.add_column("Liq", justify="right", style="dim")
    table.add_column("Vol", justify="right", style="dim")

    for opp in strong:
        edge_val = opp["edge"]
        if abs(edge_val) >= 0.15:
            edge_color = "bold green"
        elif abs(edge_val) >= 0.10:
            edge_color = "green"
        else:
            edge_color = "yellow"

        liq = opp["market"].liquidity
        vol = opp["market"].volume
        liq_str = f"${liq:,.0f}" if liq < 10000 else f"${liq/1000:.0f}k"
        vol_str = f"${vol:,.0f}" if vol < 10000 else f"${vol/1000:.0f}k"

        table.add_row(
            opp["market"].question[:45],
            f"{opp['market_prob']:.2f}",
            f"{opp['model_prob']:.2f}",
            f"[{edge_color}]{edge_val:+.1%}[/{edge_color}]",
            f"[bold]{opp['side']}[/bold]",
            f"{opp['kelly']*100:.1f}%",
            f"${opp['size']:.2f}",
            liq_str,
            vol_str,
        )

    console.print(table)

    if not strong:
        console.print("[yellow]No opportunities above threshold found.[/yellow]")
    else:
        console.print(f"\n[bold]{len(strong)} opportunities found.[/bold]")

    if unparseable and show_all:
        console.print(f"\n[dim]{len(unparseable)} markets could not be parsed:[/dim]")
        for m in unparseable:
            console.print(f"  [dim]- {m.question[:70]}[/dim]")
    elif unparseable:
        console.print(
            f"\n[dim]{len(unparseable)} markets could not be parsed "
            f"(use --show-all to see them)[/dim]"
        )


@cli.command()
@click.option("--market-id", "-m", required=True, help="Market condition ID")
@click.option("--side", "-s", required=True, type=click.Choice(["YES", "NO"]))
@click.option("--size", required=True, type=float, help="Position size in USDC")
@click.option("--price", "-p", default=None, type=float, help="Limit price")
@click.option("--yes", "confirmed", is_flag=True, help="Skip confirmation prompt")
@click.pass_context
def trade(ctx, market_id: str, side: str, size: float, price: float | None, confirmed: bool):
    """Place a trade on a Polymarket weather market."""
    from weatherpolybot.polymarket.gamma import GammaClient
    from weatherpolybot.polymarket.trader import Trader

    settings = ctx.obj["config"]
    gamma = GammaClient()
    market = gamma.get_market_by_id(market_id)
    if not market:
        console.print(f"[red]Market not found: {market_id}[/red]")
        return

    if price is None:
        price = market.yes_price if side == "YES" else market.no_price

    token_id = market.yes_token_id if side == "YES" else market.no_token_id
    if not token_id:
        console.print("[red]Could not find token ID for this market[/red]")
        return

    dry_str = " [DRY RUN]" if settings.dry_run else ""
    console.print(f"\n[bold]Trade Details{dry_str}:[/bold]")
    console.print(f"  Market: {market.question}")
    console.print(f"  Side: {side}")
    console.print(f"  Size: ${size:.2f}")
    console.print(f"  Price: {price:.4f}")

    if not confirmed:
        if not click.confirm("\nProceed with trade?"):
            console.print("[yellow]Trade cancelled.[/yellow]")
            return

    trader = Trader(settings)
    result = trader.place_limit_order(token_id=token_id, side="BUY", size=size, price=price)

    if result.get("status") == "dry_run":
        console.print("\n[yellow]Logged dry-run trade to trades.jsonl[/yellow]")
    elif result.get("status") == "placed":
        console.print("\n[green]Order placed successfully![/green]")
    else:
        console.print(f"\n[red]Trade result: {result}[/red]")


@cli.command()
@click.pass_context
def status(ctx):
    """Show current configuration and API status."""
    settings = ctx.obj["config"]

    table = Table(title="Configuration")
    table.add_column("Setting")
    table.add_column("Value")

    table.add_row("Forecast Source", "[green]Open-Meteo Multi-Model Ensemble[/green]")
    table.add_row("Models", "ECMWF IFS + GFS + ICON + GEM")
    table.add_row("Ensemble Members", "~140+")
    trading_status = "[green]configured[/green]" if settings.polymarket_private_key else "[yellow]read-only[/yellow]"
    table.add_row("Trading Credentials", trading_status)
    table.add_row("Dry Run", str(settings.dry_run))
    table.add_row("Min Edge Threshold", f"{settings.min_edge_threshold:.0%}")
    table.add_row("Max Position", f"{settings.max_position_fraction:.0%}")
    table.add_row("Bankroll", f"${settings.bankroll:,.2f}")
    table.add_row("Kelly Multiplier", f"{settings.kelly_multiplier:.0%}")

    console.print(table)


def main():
    cli()


if __name__ == "__main__":
    main()
