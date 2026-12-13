"""Estimate scheduled Muni job accessibility using GTFS and Census data."""
import argparse
import hashlib
import json
import os
from datetime import date
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests
from scipy.spatial import cKDTree

LODES_YEAR = 2023
JOBS_URL = f"https://lehd.ces.census.gov/data/lodes/LODES8/ca/wac/ca_wac_S000_JT00_{LODES_YEAR}.csv.gz"
TRACT_URL = "https://www2.census.gov/geo/tiger/TIGER2024/TRACT/tl_2024_06_tract.zip"
ACS_URL = "https://api.census.gov/data/2024/acs/acs5"
WALK_SPEED = 1.2  # meters per second; straight-line approximation
WALK_LIMIT = 800  # meters per access, egress or transfer leg
TRANSFER_BUFFER = 60
BUDGETS = (15, 30, 45)


def seconds(value):
    h, m, s = map(int, value.split(":"))
    if h < 0 or not 0 <= m < 60 or not 0 <= s < 60:
        raise ValueError(f"Invalid GTFS time: {value}")
    return 3600*h + 60*m + s


def table(zipfile, name, required=True):
    if name not in zipfile.namelist():
        if required:
            raise ValueError(f"Missing {name}")
        return pd.DataFrame()
    with zipfile.open(name) as f:
        return pd.read_csv(f, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def active_services(calendar, exceptions, day):
    key = day.strftime("%Y%m%d")
    active = set()
    if not calendar.empty:
        weekday = day.strftime("%A").lower()
        mask = ((calendar.start_date <= key) & (calendar.end_date >= key)
                & (calendar[weekday] == "1"))
        active = set(calendar.loc[mask, "service_id"])
    if not exceptions.empty:
        for row in exceptions.loc[exceptions.date == key].itertuples():
            if row.exception_type == "1":
                active.add(row.service_id)
            elif row.exception_type == "2":
                active.discard(row.service_id)
    return active


def read_feed(path, day, start, finish):
    with ZipFile(path) as z:
        active = active_services(table(z, "calendar.txt", False),
                                 table(z, "calendar_dates.txt", False), day)
        trips = table(z, "trips.txt")
        ids = set(trips.loc[trips.service_id.isin(active), "trip_id"])
        if not ids:
            raise ValueError("No scheduled trips for this date; check feed validity.")
        freq = table(z, "frequencies.txt", False)
        if not freq.empty and freq.trip_id.isin(ids).any():
            raise ValueError("This feed contains active frequency-based trips, not supported.")
        times = table(z, "stop_times.txt")
        times = times.loc[times.trip_id.isin(ids)].copy()
        stops = table(z, "stops.txt")
    # Keep only actual stops referenced by the active timetable.
    stops = stops.loc[stops.stop_id.isin(times.stop_id)].copy()
    if stops.stop_id.duplicated().any():
        raise ValueError("Duplicate stop IDs")
    stops = gpd.GeoDataFrame(stops, geometry=gpd.points_from_xy(
        pd.to_numeric(stops.stop_lon), pd.to_numeric(stops.stop_lat)),
        crs=4326).to_crs(26910).reset_index(drop=True)
    index = dict(zip(stops.stop_id, stops.index))
    times["sequence"] = pd.to_numeric(times.stop_sequence)
    times = times.sort_values(["trip_id", "sequence"])
    for field in ("pickup_type", "drop_off_type"):
        if field not in times:
            times[field] = "0"
    if times[["arrival_time", "departure_time"]].eq("").any().any():
        raise ValueError("Missing timetable times; interpolation not supported.")
    connections = []
    for trip, rows in times.groupby("trip_id", sort=False):
        rows = list(rows.itertuples())
        for i, (u, v) in enumerate(zip(rows, rows[1:])):
            dep, arr = seconds(u.departure_time), seconds(v.arrival_time)
            if arr < dep:
                raise ValueError(f"Non-monotonic trip {trip}")
            if dep < start or arr > finish:
                continue
            connections.append((dep, arr, trip, i, index[u.stop_id],
                                index[v.stop_id], u.pickup_type in ("", "0"),
                                v.drop_off_type in ("", "0")))
    connections.sort(key=lambda c: (c[0], c[2], c[3]))
    if not connections:
        raise ValueError("No connections in requested time window")
    return stops, connections


def xy(frame):
    return np.column_stack((frame.geometry.x, frame.geometry.y))


def walking_links(points, tree, stop_xy):
    links = []
    for point in points:
        ids = np.array(tree.query_ball_point(point, WALK_LIMIT), dtype=int)
        distances = np.linalg.norm(stop_xy[ids] - point, axis=1)
        links.append(list(zip(ids.tolist(), np.ceil(distances / WALK_SPEED).astype(int).tolist())))
    return links


def earliest_arrivals(connections, footpaths, access, start, finish):
    """Chronological connection scan with staying aboard and walking transfers."""
    n = len(footpaths)
    arrival = np.full(n, np.inf)
    board_ready = np.full(n, np.inf)
    aboard = set()
    for stop, walk in access:
        arrival[stop] = min(arrival[stop], start + walk)
        board_ready[stop] = min(board_ready[stop], start + walk)
    for dep, arr, trip, seq, u, v, pickup, dropoff in connections:
        if dep > finish:
            break
        if trip not in aboard and not (pickup and board_ready[u] <= dep):
            continue
        aboard.add(trip)
        if not dropoff:
            continue
        if arr < arrival[v]:
            arrival[v] = arr
        # Relax transfer labels even if an initial walk reached v earlier.
        board_ready[v] = min(board_ready[v], arr + TRANSFER_BUFFER)
        for neighbor, walk in footpaths[v]:
            t = arr + walk
            if t < arrival[neighbor]:
                arrival[neighbor] = t
            board_ready[neighbor] = min(board_ready[neighbor], t + TRANSFER_BUFFER)
    return arrival


def download(url, cache):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / url.rsplit("/", 1)[-1]
    if not path.exists():
        temp = path.with_suffix(path.suffix + ".part")
        with requests.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            with temp.open("wb") as f:
                for chunk in r.iter_content(1024*1024):
                    f.write(chunk)
        temp.replace(path)
    return path


def load_tracts(cache):
    tracts = gpd.read_file(download(TRACT_URL, cache))
    tracts = tracts.loc[tracts.COUNTYFP == "075",
                        ["GEOID", "INTPTLAT", "INTPTLON", "geometry"]].copy()
    tracts = tracts.to_crs(26910).sort_values("GEOID").reset_index(drop=True)
    chunks = pd.read_csv(download(JOBS_URL, cache), usecols=["w_geocode", "C000"],
                         dtype={"w_geocode": str}, chunksize=200000)
    counts = {}
    for chunk in chunks:
        sf = chunk.loc[chunk.w_geocode.str.startswith("06075")].copy()
        sf["GEOID"] = sf.w_geocode.str[:11]
        for geoid, jobs in sf.groupby("GEOID").C000.sum().items():
            counts[geoid] = counts.get(geoid, 0) + int(jobs)
    if not counts:
        raise ValueError("No SF workplace jobs found")
    unmatched = set(counts) - set(tracts.GEOID)
    if unmatched:
        raise ValueError(f"Unmatched job tracts: {len(unmatched)}")
    tracts["jobs"] = tracts.GEOID.map(counts).fillna(0).astype(int)
    points = gpd.GeoSeries(gpd.points_from_xy(
        pd.to_numeric(tracts.INTPTLON), pd.to_numeric(tracts.INTPTLAT)),
        crs=4326).to_crs(26910)
    return tracts, np.column_stack((points.x, points.y))


def add_income(tracts, key):
    if not key:
        return tracts
    r = requests.get(ACS_URL, params={"get": "B19013_001E,B19001_001E",
                      "for": "tract:*", "in": "state:06 county:075", "key": key},
                      timeout=90)
    r.raise_for_status()
    header, *rows = r.json()
    data = pd.DataFrame(rows, columns=header)
    data["GEOID"] = data.state + data.county + data.tract
    for source, target in [("B19013_001E", "median_income"),
                           ("B19001_001E", "households")]:
        v = pd.to_numeric(data[source], errors="coerce")
        data[target] = v.where(v >= 0)
    return tracts.merge(data[["GEOID", "median_income", "households"]],
                        on="GEOID", how="left", validate="one_to_one")


def run(args):
    day = date.fromisoformat(args.date)
    start = seconds(args.departure + ":00")
    finish = start + max(BUDGETS)*60
    tracts, points = load_tracts(args.cache)
    stops, connections = read_feed(args.gtfs, day, start, finish)
    stop_xy = xy(stops)
    tree = cKDTree(stop_xy)
    footpaths = walking_links(stop_xy, tree, stop_xy)
    access = walking_links(points, tree, stop_xy)
    jobs = tracts.jobs.to_numpy()
    rows = []
    for i, point in enumerate(points):
        arr = earliest_arrivals(connections, footpaths, access[i], start, finish)
        # Include direct walking, not only trips using transit.
        elapsed = np.ceil(np.linalg.norm(points - point, axis=1) / WALK_SPEED)
        for j, links in enumerate(access):
            via = min((arr[s] + w - start for s, w in links), default=np.inf)
            elapsed[j] = min(elapsed[j], via)
        row = {"GEOID": tracts.GEOID.iloc[i]}
        for budget in BUDGETS:
            row[f"jobs_{budget}min"] = int(jobs[elapsed <= budget*60].sum())
        if not (row["jobs_15min"] <= row["jobs_30min"] <= row["jobs_45min"] <= jobs.sum()):
            raise AssertionError("Invalid cumulative accessibility")
        rows.append(row)
    downtown = gpd.GeoSeries(gpd.points_from_xy([-122.4020], [37.7890]),
                             crs=4326).to_crs(26910).iloc[0]
    tracts["downtown_distance_km"] = np.linalg.norm(points - [downtown.x, downtown.y], axis=1)/1000
    result = tracts.merge(pd.DataFrame(rows), on="GEOID", validate="one_to_one")
    result = add_income(result, os.getenv("CENSUS_API_KEY"))
    args.output.mkdir(parents=True, exist_ok=True)
    result.drop(columns="geometry").to_csv(args.output / "accessibility.csv", index=False)
    result.to_file(args.output / "accessibility.geojson", driver="GeoJSON")
    fig, axes = plt.subplots(1, 3, figsize=(15, 7), constrained_layout=True)
    for budget, ax in zip(BUDGETS, axes):
        result.plot(column=f"jobs_{budget}min", vmin=0, vmax=int(jobs.sum()),
                    cmap="viridis", edgecolor="white", linewidth=.2, ax=ax)
        ax.set_title(f"{budget} minutes")
        ax.set_axis_off()
    sm = plt.cm.ScalarMappable(cmap="viridis", norm=plt.Normalize(0, jobs.sum()))
    fig.colorbar(sm, ax=axes.tolist(), shrink=.55, label="Estimated reachable SF jobs")
    fig.suptitle(f"Muni and walking accessibility | {day} {args.departure}")
    fig.savefig(args.output / "accessibility.png", dpi=180)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(8, 5), constrained_layout=True)
    ax.scatter(result.downtown_distance_km, result.jobs_30min, alpha=.65)
    ax.set(xlabel="Straight-line distance to downtown (km)", ylabel="SF jobs reachable in 30 min")
    fig.savefig(args.output / "distance_vs_access.png", dpi=180)
    plt.close(fig)
    if "median_income" in result:
        valid = result.dropna(subset=["median_income", "jobs_30min"])
        valid = valid.loc[valid.households > 0]
        fig, ax = plt.subplots(figsize=(8, 5), constrained_layout=True)
        ax.scatter(valid.median_income, valid.jobs_30min, alpha=.65)
        ax.set(xlabel="Tract median household income (2024 dollars)",
               ylabel="SF jobs reachable in 30 min")
        fig.savefig(args.output / "income_vs_access.png", dpi=180)
        plt.close(fig)
    metadata = {"date": str(day), "departure": args.departure, "lodes_year": LODES_YEAR,
                "gtfs_sha256": hashlib.sha256(args.gtfs.read_bytes()).hexdigest(),
                "total_sf_jobs": int(jobs.sum()), "tracts": len(result),
                "connections": len(connections), "walk_speed_mps": WALK_SPEED,
                "walk_leg_limit_m": WALK_LIMIT, "transfer_buffer_s": TRANSFER_BUFFER,
                "income_included": "median_income" in result}
    (args.output / "run.json").write_text(json.dumps(metadata, indent=2))
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gtfs", type=Path, required=True)
    parser.add_argument("--date", required=True, help="Service date YYYY-MM-DD")
    parser.add_argument("--departure", default="08:00", help="Local service time HH:MM")
    parser.add_argument("--cache", type=Path, default=Path(".cache"))
    parser.add_argument("--output", type=Path, default=Path("output"))
    run(parser.parse_args())
