"""Evidence behind pipeline/config/points.yaml: which ENTSOG series make up each Norwegian landing point.

Prints, for 2024-01-01 onwards:
1. Duplicate statistics per pair of series at Dornum and Emden (from the committed history CSV, no network):
   share of identical days, median and max absolute difference (GWh/d), correlation, ratio of means; and the
   daily sums that the pick/sum choices imply.
2. ENTSOG capacity, allocation and gas quality per series (network on the first run, then the cache in
   data/raw/entsog_evidence/): the Firm Technical and Interruptible Total capacities, max daily flow vs
   capacity, whether the allocations add up to the physical flow, and the energy-weighted GCV.
3. The conversion check: ENTSOG's measured GCV vs the configured kWh per Sm3, per landing point.
4. Gassco cross-check: ENTSOG flows for one gas day, converted, vs Gassco's exit nominations for that gas day
   (a saved copy of https://umm.gassco.no/realTimeAtom.xml), per landing point.

Run from the repo root: python scripts/entsog_point_evidence.py [--atom PATH] [--live-dir PATH]
Not a pipeline module; the daily job does not depend on it.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime
from itertools import combinations
from pathlib import Path

import httpx
import pandas as pd
from defusedxml import ElementTree

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from pipeline.sources import entsog  # noqa: E402
from pipeline.transform import flows  # noqa: E402

HISTORY_CSV = REPO_ROOT / "data" / "history" / "entsog_no_entry_flows_daily.csv"
CACHE = REPO_ROOT / "data" / "raw" / "entsog_evidence"
START, END = "2024-01-01", "2026-12-07"
INDICATORS = ["Firm Technical", "Interruptible Total", "Allocation", "GCV"]
# m3 at 0 °C (ENTSOG, Regulation (EU) 2015/703 Art. 13) -> Sm3 at 15 °C: volume scales with T (ideal gas).
NM3_PER_SM3 = 273.15 / 288.15
ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}
GASSCO_TITLES = {  # realTimeAtom entry title -> landing point id
    "Exit Nomination Dornum (MSm3)": "dornum", "Exit Nomination Emden (MSm3)": "emden",
    "Exit Nomination Nybro (MSm3)": "nybro", "Exit Nomination Dunkerque (MSm3)": "dunkerque",
    "Exit Nomination Zeebrugge (MSm3)": "zeebrugge", "Exit Nomination Easington (MSm3)": "easington",
    "Exit Nomination St.Fergus (MSm3)": "st-fergus",
}
pd.set_option("display.width", 220)


def section(title: str) -> None:
    print(f"\n{'=' * 100}\n{title}\n{'=' * 100}")


def history_wide(config: flows.PointsConfig) -> pd.DataFrame:
    """Physical flow per series (columns 'pointKey operatorKey'), GWh/d, gas days from START."""
    df = pd.read_csv(HISTORY_CSV, dtype={"value": "float64"})
    df = df[df["gas_day"] >= START]
    df["series"] = df["pointKey"] + " " + df["operatorKey"]
    return df.pivot_table(index="gas_day", columns="series", values="value", aggfunc="first") / 1e6


def series_names(point: flows.LandingPoint) -> list[tuple[str, str]]:
    return [(f"{s.point_key} {s.operator_key}", s.label) for c in point.components for s in c.series]


def part1_duplicates(config: flows.PointsConfig, wide: pd.DataFrame) -> None:
    section("1. Duplicate statistics, physical flow, 2024-01-01 to 2026-12-06 (GWh/d)")
    for point in config.landing_points:
        names = series_names(point)
        if len(names) < 2:
            continue
        print(f"\n{point.name}: rule {point.rule!r}; components "
              + " + ".join("[" + " | ".join(s.label for s in c.series) + "]" for c in point.components))
        for (a, la), (b, lb) in combinations(names, 2):
            both = wide[[a, b]].dropna()
            diff = (both[a] - both[b]).abs()
            print(f"  {la:28} vs {lb:28} days {len(both)}: identical {100 * (diff == 0).mean():5.1f}%, "
                  f"within 0.1 GWh {100 * (diff <= 0.1).mean():5.1f}%, median |diff| {diff.median():8.3f}, "
                  f"max |diff| {diff.max():8.3f}, corr {both[a].corr(both[b]):7.4f}, "
                  f"mean ratio {both[a].mean() / both[b].mean():.4f}")
        all_sum = wide[[n for n, _ in names]].sum(axis=1, min_count=len(names))
        rule_sum = sum(wide[f"{c.series[0].point_key} {c.series[0].operator_key}"] for c in point.components)
        print(f"  daily sum of ALL series: max {all_sum.max():.1f} on {all_sum.idxmax()}; "
              f"configured rule ({point.rule}): max {rule_sum.max():.1f} on {rule_sum.idxmax()}, "
              f"mean {rule_sum.mean():.1f}")


def fetch_cached(client: httpx.Client, point_key: str, indicator: str) -> pd.DataFrame:
    path = CACHE / f"{indicator.replace(' ', '_')}_{point_key}_{START}_{END}.json"
    if not path.exists():
        params = {"pointKey": point_key, "indicator": indicator, "periodType": "day", "timezone": "CET",
                  "from": START, "to": END, "limit": 10000}
        for attempt in range(5):
            try:
                resp = client.get(entsog.API_URL, params=params)
            except httpx.TransportError:
                time.sleep(2 * 2**attempt)
                continue
            if resp.status_code not in entsog.RETRY_STATUSES:
                break
            time.sleep(2 * 2**attempt)
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(resp.text, encoding="utf-8")
        time.sleep(entsog.REQUEST_INTERVAL_S)
    text = path.read_text(encoding="utf-8")
    if '"operationaldata"' not in text:
        return pd.DataFrame(columns=["pointKey", "indicator", "directionKey", "periodFrom", "periodTo", "value"])
    df = pd.DataFrame(json.loads(text)["operationaldata"])
    if not (df["pointKey"].eq(point_key) & df["indicator"].eq(indicator)).all():
        raise RuntimeError(f"{path.name}: rows of another point or indicator (a filter was ignored)")
    df = df[df["directionKey"] == "entry"].copy()
    df["value"] = pd.to_numeric(df["value"].replace("", None))
    return df


def capacity_on(cap: pd.DataFrame, day: str) -> float:
    """The capacity row whose period covers gas day `day` (GWh/d); NaN if none."""
    covering = cap[(cap["periodFrom"].str[:10] <= day) & (cap["periodTo"].str[:10] > day)]
    return covering["value"].iloc[-1] / 1e6 if len(covering) else float("nan")


def part2_capacity(config: flows.PointsConfig, wide: pd.DataFrame) -> dict[str, dict[str, pd.DataFrame]]:
    section("2. ENTSOG capacity, allocation and GCV per series (entry), 2024-01-01 to 2026-12-07")
    data: dict[str, dict[str, pd.DataFrame]] = {}
    with httpx.Client(timeout=120, headers={"User-Agent": entsog.USER_AGENT}) as client:
        for key in config.point_keys():
            data[key] = {ind: fetch_cached(client, key, ind) for ind in INDICATORS}
    latest_day = "2026-12-06"
    for point in config.landing_points:
        names = series_names(point)
        print(f"\n{point.name}:")
        ft_total = 0.0
        for name, label in names:
            pk = name.split()[0]
            ft, it = data[pk]["Firm Technical"], data[pk]["Interruptible Total"]
            ft_now, it_now = capacity_on(ft, latest_day), capacity_on(it, latest_day)
            ft_total += ft_now
            print(f"  {label:28} Firm Technical on {latest_day}: {ft_now:8.1f} GWh/d "
                  f"(range since 2024 {ft['value'].min() / 1e6:.1f}-{ft['value'].max() / 1e6:.1f}); "
                  f"Interruptible Total: {it_now:.1f}")
        flow = sum(wide[f"{c.series[0].point_key} {c.series[0].operator_key}"] for c in point.components)
        all_sum = wide[[n for n, _ in names]].sum(axis=1, min_count=len(names))
        print(f"  sum of Firm Technical (every TSO's share): {ft_total:.1f} GWh/d = "
              f"{flows.to_mcmd(ft_total * 1e6, config.conversion.kwh_per_m3):.2f} mcm/d")
        print(f"  max daily flow, configured rule: {flow.max():.1f} GWh/d on {flow.idxmax()} = "
              f"{100 * flow.max() / ft_total:.1f}% of that; sum of ALL series: {all_sum.max():.1f} GWh/d = "
              f"{100 * all_sum.max() / ft_total:.1f}%")
        recent = flow[flow.index >= "2026-08-10"]
        print(f"  last 120 days: max {recent.max():.1f} GWh/d on {recent.idxmax()} = "
              f"{flows.to_mcmd(recent.max() * 1e6, config.conversion.kwh_per_m3):.2f} mcm/d")
        if len(names) > 1:
            alloc = sum(data[n.split()[0]]["Allocation"].assign(gd=lambda d: d["periodFrom"].str[:10])
                        .groupby("gd")["value"].sum() / 1e6 for n, _ in names)
            both = pd.concat({"flow": flow, "alloc": alloc}, axis=1).dropna()
            rel = (both["flow"] - both["alloc"]).abs() / both["alloc"].where(both["alloc"] > 50)
            print(f"  allocations of all series vs configured flow, {len(both)} days: within 1% on "
                  f"{100 * (rel <= 0.01).mean():.1f}%, within 3% on {100 * (rel <= 0.03).mean():.1f}%, "
                  f"mean flow/allocations {both['flow'].mean() / both['alloc'].mean():.4f}; on {latest_day}: "
                  f"flow {both.loc[latest_day, 'flow']:.1f}, allocations {both.loc[latest_day, 'alloc']:.1f}")
    return data


def part3_gcv(config: flows.PointsConfig, data: dict[str, dict[str, pd.DataFrame]], wide: pd.DataFrame) -> None:
    section("3. Conversion check: ENTSOG GCV (kWh/Nm3, 25 °C / 0 °C) vs configured kWh per Sm3")
    factor = config.conversion.kwh_per_m3
    print(f"configured: {factor} kWh/Sm3 ({factor * 3.6:.2f} MJ/Sm3); source {config.conversion.source_url}")
    weighted_energy = weighted_volume = 0.0
    for point in config.landing_points:
        pk = point.components[0].series[0].point_key
        gcv = data[pk]["GCV"].assign(gd=lambda d: d["periodFrom"].str[:10]).set_index("gd")["value"]
        gcv = gcv[(gcv > 9) & (gcv < 14)]  # 0 or empty on days without flow
        flow = wide[f"{pk} {point.components[0].series[0].operator_key}"].reindex(gcv.index).dropna()
        gcv = gcv.reindex(flow.index)
        recent = gcv.index >= "2026-08-10"
        mean_n = (gcv[recent] * flow[recent]).sum() / flow[recent].sum()
        mean_s = mean_n * NM3_PER_SM3
        print(f"  {point.name:22} {pk}: flow-weighted GCV last 120 days {mean_n:.3f} kWh/Nm3 = {mean_s:.3f} "
              f"kWh/Sm3 = {mean_s * 3.6:.2f} MJ/Sm3 ({100 * (mean_s / factor - 1):+.1f}% vs configured); "
              f"range {gcv[recent].min():.3f}-{gcv[recent].max():.3f} kWh/Nm3")
        if point.in_norway_total:
            weighted_energy += flow[recent].sum()
            weighted_volume += (flow[recent] / (gcv[recent] * NM3_PER_SM3)).sum()
    overall = weighted_energy / weighted_volume
    print(f"  Norway total points (first series of each), energy / volume: {overall:.3f} kWh/Sm3 "
          f"({100 * (overall / factor - 1):+.1f}% vs configured {factor})")


def part4_gassco(config: flows.PointsConfig, atom_path: Path, live_dir: Path) -> None:
    section(f"4. Gassco exit nominations ({atom_path.name}) vs ENTSOG flows converted at "
            f"{config.conversion.kwh_per_m3} kWh/Sm3")
    root = ElementTree.parse(atom_path).getroot()
    updated = datetime.fromisoformat(root.find("a:updated", ATOM_NS).text.replace("Z", "+00:00"))
    gas_day = (updated.astimezone(flows.GAS_DAY_TZ) - pd.Timedelta(hours=6)).date()
    noms = {e.find("a:title", ATOM_NS).text: float(e.find("a:content", ATOM_NS).text)
            for e in root.findall("a:entry", ATOM_NS)}
    print(f"feed updated {updated:%Y-%m-%d %H:%M} UTC -> nominations for gas day {gas_day}")
    rows = []
    latest_files: dict[str, Path] = {}
    for path in sorted(live_dir.glob("operationaldata_*.json")):
        latest_files[path.name.split("_")[1]] = path  # sorted by name: the newest stamp wins
    for path in latest_files.values():
        rows.extend(json.loads(path.read_text(encoding="utf-8")).get("operationaldata", []))
    usable = flows.usable_rows(entsog.parse_flows(rows), config, pd.Timestamp.now(tz="UTC").to_pydatetime())
    days = flows.point_days(usable, config)
    if gas_day not in days.kwh.index:
        print(f"ENTSOG has no complete data for {gas_day} in {live_dir}; run the daily job first")
        return
    total_entsog = total_gassco = 0.0
    complete = True
    for point in config.landing_points:
        mcmd = flows.to_mcmd(days.kwh.loc[gas_day, point.id], config.conversion.kwh_per_m3)
        title = next(t for t, pid in GASSCO_TITLES.items() if pid == point.id)
        nom = noms[title]
        if pd.isna(mcmd):
            print(f"  {point.name:22} ENTSOG    (no complete value for {gas_day} yet)   Gassco nomination {nom:7.2f} MSm3")
            complete &= not point.in_norway_total
            continue
        print(f"  {point.name:22} ENTSOG {mcmd:7.2f} mcm/d   Gassco nomination {nom:7.2f} MSm3   "
              f"ratio ENTSOG/Gassco {mcmd / nom:6.3f}" + ("   (not in the Norway total)" if not point.in_norway_total else ""))
        if point.in_norway_total:
            total_entsog += mcmd
            total_gassco += nom
    label = "Norway total" if complete else "Norway, points with data"
    print(f"  {label:22} ENTSOG {total_entsog:7.2f} mcm/d   Gassco nominations {total_gassco:7.2f} MSm3   "
          f"ratio {total_entsog / total_gassco:6.3f}")
    other = {t: v for t, v in noms.items() if t not in GASSCO_TITLES}
    print("  other Gassco entries:", "; ".join(f"{t.replace('Exit Nomination ', '')} {v}" for t, v in other.items()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--atom", type=Path, default=REPO_ROOT / "data" / "raw" / "datacheck" / "gassco_realTimeAtom.xml")
    parser.add_argument("--live-dir", type=Path, default=entsog.RAW_DIR)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    config = flows.load_points()
    wide = history_wide(config)
    part1_duplicates(config, wide)
    data = part2_capacity(config, wide)
    part3_gcv(config, data, wide)
    part4_gassco(config, args.atom, args.live_dir)
    print(f"\nprinted {date.today()}")


if __name__ == "__main__":
    main()
