"""Bedside monitor simulator: streams replayed MIMIC stays to the TrustICU API.

    python -m simulator.run --api http://localhost:8000 --speed 60

--speed 60 means one real second is one minute of monitor time, so a day of
ICU care plays in 24 minutes. It also acts as the hospital's ADT feed: when a
stay ends it reports the discharge or death, and admits the next patient
into the free bed after a short gap.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import numpy as np
import pandas as pd

from app.config import RUNTIME_DIR
from simulator.replay import StayReplay, admission_payload, died_in_hospital, eligible_stays

BED_TURNOVER = timedelta(hours=2)  # monitor time a bed stays empty between patients


class HospitalFeed:
    def __init__(self, client: httpx.Client, slug: str, key: str, stays: pd.DataFrame, rng: np.random.Generator):
        self.client, self.slug, self.headers = client, slug, {"X-Device-Key": key}
        self.stays = stays.set_index("stay_id", drop=False)
        self.rng = rng
        self.replays: dict[str, StayReplay | None] = {}
        self.free_since: dict[str, datetime] = {}
        self.clock = datetime.now(timezone.utc).replace(tzinfo=None)
        self._load_beds()

    def _load_beds(self) -> None:
        r = self.client.get("/api/device/beds", headers=self.headers)
        r.raise_for_status()
        last = []
        for b in r.json()["beds"]:
            st = b["stay"]
            if st and st["mimic_stay_id"] in self.stays.index:
                row = self.stays.loc[st["mimic_stay_id"]]
                self.replays[b["bed"]] = StayReplay(_as_row(row), timedelta(seconds=st["time_shift_s"]))
                if st["last_ts"]:
                    last.append(pd.Timestamp(st["last_ts"]).to_pydatetime())
            else:
                self.replays[b["bed"]] = None
        if last:
            self.clock = max(last)
        for bed, rep in self.replays.items():
            if rep is None:
                self.free_since[bed] = self.clock

    def busy_mimic_ids(self) -> set[int]:
        return {int(r.row.stay_id) for r in self.replays.values() if r is not None}

    def tick(self, step: timedelta, pool: list[int]) -> None:
        prev, self.clock = self.clock, self.clock + step
        readings = []
        for bed, rep in self.replays.items():
            if rep is None:
                if self.clock - self.free_since[bed] >= BED_TURNOVER and pool:
                    self._admit(bed, pool.pop(0))
                continue
            t0, t1 = rep.to_mimic(prev), rep.to_mimic(self.clock)
            if t1 >= rep.end:
                self._post(
                    "/api/device/end-stay",
                    {"bed": bed, "ts": rep.to_monitor(rep.end).isoformat(), "status": rep.end_kind, "died_in_hospital": died_in_hospital(rep.row)},
                )
                print(f"[{self.slug}] {bed}: {rep.end_kind}")
                self.replays[bed] = None
                self.free_since[bed] = self.clock
                continue
            vit = rep.vitals_at(t1, self.rng)
            labs = [{"name": l["name"], "value": l["value"]} for l in rep.labs_between(t0, t1)]
            readings.append({"bed": bed, "ts": self.clock.isoformat(), "vitals": vit, "labs": labs})
        if readings:
            self._post("/api/device/readings", {"readings": readings})

    def _admit(self, bed: str, mimic_stay_id: int) -> None:
        row = _as_row(self.stays.loc[mimic_stay_id])
        shift = pd.Timestamp(self.clock) - row.intime
        self._post("/api/device/admit", admission_payload(row, bed, self.clock, shift.total_seconds(), self.slug))
        self.replays[bed] = StayReplay(row, shift)
        print(f"[{self.slug}] {bed}: admitted MIMIC stay {mimic_stay_id}")

    def _post(self, path: str, body: dict) -> None:
        r = self.client.post(path, json=body, headers=self.headers)
        if r.status_code >= 400:
            print(f"[{self.slug}] {path} -> {r.status_code} {r.text[:200]}")


def _as_row(series: pd.Series):
    return next(pd.DataFrame([series]).itertuples(index=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--speed", type=float, default=60.0, help="monitor seconds per real second")
    ap.add_argument("--tick", type=float, default=1.0, help="real seconds between readings")
    ap.add_argument("--devices", default=str(RUNTIME_DIR / "devices.json"))
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()

    keys = json.loads(open(args.devices).read())
    stays = eligible_stays()
    rng = np.random.default_rng(args.seed)
    client = httpx.Client(base_url=args.api, timeout=10)
    for _ in range(120):  # the API may still be starting
        try:
            client.get("/api/health").raise_for_status()
            break
        except httpx.HTTPError:
            time.sleep(1)
    feeds = [HospitalFeed(client, slug, key, stays, rng) for slug, key in keys.items()]
    busy = set().union(*(f.busy_mimic_ids() for f in feeds))
    pool = [int(s) for s in rng.permutation(stays["stay_id"].to_numpy()) if int(s) not in busy]
    step = timedelta(seconds=args.tick * args.speed)
    print(f"Streaming {sum(r is not None for f in feeds for r in f.replays.values())} beds at {args.speed:g}x")
    while True:
        started = time.monotonic()
        for f in feeds:
            f.tick(step, pool)
            if not pool:  # every stay has been played; start over, skipping ones still on a monitor
                busy = set().union(*(f.busy_mimic_ids() for f in feeds))
                pool = [int(s) for s in rng.permutation(stays["stay_id"].to_numpy()) if int(s) not in busy]
        time.sleep(max(0.0, args.tick - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
