"""Load REAL market prices (Agmarknet / data.gov.in CSV export) into the database.

    python backend/import_prices.py path/to/agmarknet.csv [--replace]

Accepted column names (case-insensitive; the data.gov.in "Current daily price of various
commodities from various markets" export works as-is):
    State, District, Market, Commodity, Arrival_Date, Min_Price, Max_Price, Modal_Price
Optional: Arrivals (quintals). Prices are Rs per quintal.
"""
import csv
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
from db import connect, init_db  # noqa: E402

ALIASES = {"arrival_date": "date", "arrival date": "date", "min_price": "min_price", "min price": "min_price",
           "max_price": "max_price", "max price": "max_price", "modal_price": "modal_price",
           "modal price": "modal_price", "arrivals": "arrivals_qtl", "arrivals_qtl": "arrivals_qtl"}


def _date(v):
    for f in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d-%b-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(str(v).strip(), f).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def main(path, replace=False):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        cols = {c: ALIASES.get(c.strip().lower(), c.strip().lower()) for c in (rd.fieldnames or [])}
        need = {"date", "market", "commodity", "modal_price"}
        if not need <= set(cols.values()):
            sys.exit(f"CSV must contain columns {need}; found {list(cols.values())}")
        rows = []
        for raw in rd:
            r = {cols[k]: v for k, v in raw.items() if k in cols}
            d, m = _date(r.get("date")), _num(r.get("modal_price"))
            if not d or m is None:
                continue
            rows.append((d, r.get("state"), r.get("district"), r["market"], r["commodity"], _num(r.get("min_price")),
                         _num(r.get("max_price")), m, _num(r.get("arrivals_qtl"))))
    init_db()
    db = connect()
    db.execute("BEGIN")
    if replace:
        db.execute("DELETE FROM market_prices")
    db.executemany(
        "INSERT INTO market_prices(date,state,district,market,commodity,min_price,max_price,modal_price,arrivals_qtl) VALUES(?,?,?,?,?,?,?,?,?)",
        rows)
    db.execute("COMMIT")
    print(f"Imported {len(rows)} rows at {datetime.now():%H:%M}. Update market.MARKETS / CROPS to match your data.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], "--replace" in sys.argv)
