"""Probe free sources of a TTF forward curve (Phase 4.7, Part A): prices for months beyond the front month.

Not a pipeline module: nothing here is imported by the jobs, and the site never calls these sources. Every response
is saved under data/raw/probes/phase-4.7/ (gitignored) and the findings are printed, so docs/data-sources.md
("Candidates: TTF forward curve") can quote them.

Probes (each only reads; none needs a key):
1. yahoo: Yahoo's own TTF=F record names the contract it shows (`underlyingSymbol`, e.g. "TTFF27.NYM" =
   F (January) 27 on NYMEX). The probe reads that symbol from Yahoo first and then asks for the same pattern with the
   next 24 month codes (F G H J K M N Q U V X Z: the standard futures month letters). The pattern is Yahoo's, not
   invented; a symbol that returns nothing is reported as nothing.
2. url: fetch a public page or file named on the command line (ICE Endex, EEX, CME, THE pages found by hand) and save
   it, to show what a page serves without a browser.

Run from the repo root:
    python scripts/probe_ttf_forward_curve.py yahoo
    python scripts/probe_ttf_forward_curve.py url NAME URL [--accept application/json]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "data" / "raw" / "probes" / "phase-4.7"
USER_AGENT = "north-sea-gas-monitor/0.1 (student portfolio project; forward-curve probe)"
MONTH_CODES = "FGHJKMNQUVXZ"  # futures month letters, January..December


def month_symbols(first_symbol: str, n: int) -> list[str]:
    """The next n month-coded symbols after Yahoo's own front-month symbol, in its pattern ("TTFF27.NYM")."""
    root, rest = first_symbol[:3], first_symbol[3:]
    code, year, suffix = rest[0], int(rest[1:3]), rest[3:]
    month = MONTH_CODES.index(code)
    out = []
    for _ in range(n):
        month += 1
        if month == 12:
            month, year = 0, year + 1
        out.append(f"{root}{MONTH_CODES[month]}{year:02d}{suffix}")
    return out


def probe_yahoo(n_months: int) -> int:
    import yfinance as yf  # the pipeline's own Yahoo client (pyproject.toml)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    front = yf.Ticker("TTF=F").info
    keep = {k: front.get(k) for k in ("symbol", "shortName", "exchange", "currency", "underlyingSymbol", "expireDate",
                                     "contractSymbol", "quoteType")}
    print("TTF=F info (Yahoo):", json.dumps(keep, default=str))
    underlying = front.get("underlyingSymbol")
    if not underlying:
        print("Yahoo gives no underlyingSymbol for TTF=F: nothing to probe")
        return 1
    if front.get("expireDate"):
        print(f"  expireDate as UTC date: {datetime.fromtimestamp(front['expireDate'], UTC).date()}")
    report: dict[str, dict] = {"_front": keep}
    for symbol in [underlying, *month_symbols(underlying, n_months)]:
        frame = yf.download(symbol, period="max", interval="1d", auto_adjust=False, progress=False)
        info: dict = {}
        try:
            raw = yf.Ticker(symbol).info or {}
            info = {k: raw.get(k) for k in ("shortName", "exchange", "expireDate", "quoteType", "regularMarketPrice")}
        except Exception as exc:  # yfinance raises on unknown symbols in some versions
            info = {"error": repr(exc)}
        if frame is None or frame.empty:
            print(f"{symbol}: no rows; info {json.dumps(info, default=str)}")
            report[symbol] = {"rows": 0, "info": info}
            continue
        frame = frame.droplevel(1, axis=1) if hasattr(frame.columns, "levels") and frame.columns.nlevels > 1 else frame
        frame.to_csv(OUT_DIR / f"yahoo_{symbol.replace('.', '_')}_{stamp}.csv")
        first, last = frame.index[0].date(), frame.index[-1].date()
        print(f"{symbol}: {len(frame)} rows {first}..{last}; info {json.dumps(info, default=str)}")
        print(frame[["Close", "Volume"]].tail(5).to_string())
        report[symbol] = {"rows": len(frame), "first": str(first), "last": str(last), "info": info,
                          "tail": frame[["Close", "Volume"]].tail(5).reset_index().astype(str).to_dict("records")}
    (OUT_DIR / f"yahoo_summary_{stamp}.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return 0


def probe_url(name: str, url: str, accept: str | None) -> int:
    import httpx

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    with httpx.Client(timeout=30, follow_redirects=True, headers=headers) as client:
        response = client.get(url)
    suffix = ".json" if "json" in response.headers.get("content-type", "") else ".html"
    path = OUT_DIR / f"{name}_{date.today().isoformat()}{suffix}"
    path.write_bytes(response.content)
    print(f"{name}: HTTP {response.status_code}, {response.headers.get('content-type')}, {len(response.content)} bytes,"
          f" final URL {response.url}; saved {path.relative_to(REPO_ROOT)}")
    return 0 if response.status_code == 200 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="probe", required=True)
    yahoo = sub.add_parser("yahoo")
    yahoo.add_argument("--months", type=int, default=24)
    url = sub.add_parser("url")
    url.add_argument("name")
    url.add_argument("url")
    url.add_argument("--accept")
    args = parser.parse_args(argv)
    if args.probe == "yahoo":
        return probe_yahoo(args.months)
    return probe_url(args.name, args.url, args.accept)


if __name__ == "__main__":
    sys.exit(main())
