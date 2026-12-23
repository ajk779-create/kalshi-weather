"""Hourly airport temperatures (free, from Iowa State) for every city Kalshi settles on."""
import io
import sys
import time

import pandas as pd
import requests

STATIONS = {  # series suffix: (airport, UTC offset in standard time, network id)
    "NY": ("NYC", -5), "CHI": ("MDW", -6), "MIA": ("MIA", -5), "AUS": ("AUS", -6), "LAX": ("LAX", -8), "DEN": ("DEN", -7),
    "PHIL": ("PHL", -5), "TSFO": ("SFO", -8), "TPHX": ("PHX", -7), "TATL": ("ATL", -5), "TSEA": ("SEA", -8), "TBOS": ("BOS", -5),
    "TDAL": ("DFW", -6), "TDC": ("DCA", -5), "TLV": ("LAS", -8), "THOU": ("HOU", -6), "TMIN": ("MSP", -6), "TNOLA": ("MSY", -6),
    "TSATX": ("SAT", -6), "TOKC": ("OKC", -6)}


def fetch(station, start, end):
    p = [("station", station), ("data", "tmpf"), ("data", "max_tmpf_6hr"), ("tz", "Etc/UTC"), ("format", "onlycomma"), ("missing", "empty"),
         ("report_type", 3), ("report_type", 4), ("year1", start.year), ("month1", start.month), ("day1", start.day),
         ("year2", end.year), ("month2", end.month), ("day2", end.day)]
    for i in range(6):  # a free university service that asks for slow, single-file requests
        r = requests.get("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py", params=p, timeout=90)
        if r.status_code != 429:
            break
        time.sleep(10 * (i + 1))
    r.raise_for_status()
    d = pd.read_csv(io.StringIO(r.text))
    d["t"] = (pd.to_datetime(d.valid) - pd.Timestamp("1970-01-01")).dt.total_seconds().astype("int64")
    return d


if __name__ == "__main__":
    out = []
    for k, (st, off) in STATIONS.items():
        d = fetch(st, pd.Timestamp("2026-10-15"), pd.Timestamp("2026-12-24"))
        out.append(d.assign(city=k, off=off))
        print(k, st, len(d), flush=True)
        time.sleep(4)
    pd.concat(out).to_pickle(sys.argv[1])
