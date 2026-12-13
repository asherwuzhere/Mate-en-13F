"""Compare spatial aggregation of SF household income estimates."""
import argparse
import os
from pathlib import Path

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests

YEAR = 2024
API = f"https://api.census.gov/data/{YEAR}/acs/acs5"
TIGER = f"https://www2.census.gov/geo/tiger/TIGER{YEAR}/BG/tl_{YEAR}_06_bg.zip"
FIELDS = [f"B19001_{i:03d}E" for i in range(1, 11)]


def load_income(key):
    if not key:
        raise ValueError("Set CENSUS_API_KEY (free key: https://api.census.gov/data/key_signup.html)")
    response = requests.get(API, params={
        "get": ",".join(FIELDS), "for": "block group:*",
        "in": "state:06 county:075 tract:*", "key": key
    }, timeout=90)
    if not response.ok:
        raise RuntimeError(f"Census API returned HTTP {response.status_code}")
    header, *rows = response.json()
    data = pd.DataFrame(rows, columns=header)
    data["GEOID"] = data["state"] + data["county"] + data["tract"] + data["block group"]
    estimates = data[FIELDS].apply(pd.to_numeric, errors="coerce")
    valid = estimates.notna().all(axis=1) & estimates.ge(0).all(axis=1)
    data["households"] = estimates[FIELDS[0]]
    data["under50k"] = estimates[FIELDS[1:]].sum(axis=1)
    valid &= data["households"].gt(0) & data["under50k"].le(data["households"])
    print(f"Excluded {int((~valid).sum())} invalid or zero-household block groups")
    return data.loc[valid, ["GEOID", "households", "under50k"]].copy()


def load_geometry(cache):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"tl_{YEAR}_06_bg.zip"
    if not path.exists():
        with requests.get(TIGER, stream=True, timeout=120) as response:
            response.raise_for_status()
            temporary = path.with_suffix(".part")
            with temporary.open("wb") as file:
                for chunk in response.iter_content(1024 * 1024):
                    file.write(chunk)
            temporary.replace(path)
    geometry = gpd.read_file(path)
    return geometry.loc[geometry["COUNTYFP"] == "075", ["GEOID", "geometry"]].to_crs(26910)


def add_share(frame):
    return frame.assign(share=frame.under50k / frame.households)


def aggregate(frame, column):
    totals = frame.dissolve(by=column, aggfunc={"households": "sum", "under50k": "sum"})
    return add_share(totals)


def grid_labels(frame, width, offset):
    # Representative points stay inside polygons; assign whole block groups.
    points = frame.geometry.representative_point()
    x = np.floor((points.x - offset) / width).astype(int)
    y = np.floor((points.y - offset) / width).astype(int)
    return x.astype(str) + ":" + y.astype(str)


def statistics(frame):
    h = frame.households.to_numpy()
    p = frame.share.to_numpy()
    mean = np.average(p, weights=h)
    return {
        "zones": len(frame), "households": int(h.sum()),
        "under50k_households": int(frame.under50k.sum()),
        "city_share_pct": 100 * mean,
        "between_zone_sd_pp": 100 * np.sqrt(np.average((p - mean)**2, weights=h)),
        "households_in_majority_under50k_zones_pct": 100 * h[p >= 0.5].sum() / h.sum(),
    }


def run(key, output, cache):
    income = load_income(key)
    geometry = load_geometry(cache)
    bg = add_share(geometry.merge(income, on="GEOID", validate="one_to_one"))
    if len(bg) != len(income):
        raise ValueError("Not all valid income records matched TIGER geometry")
    if bg.empty:
        raise ValueError("No valid block groups")
    bg["tract"] = bg.GEOID.str[:11]
    bg["grid_a"] = grid_labels(bg, 2000, 0)
    bg["grid_b"] = grid_labels(bg, 2000, 1000)
    layers = {
        "Block groups": bg,
        "Census tracts": aggregate(bg, "tract"),
        "2 km grid A": aggregate(bg, "grid_a"),
        "2 km grid B (shifted)": aggregate(bg, "grid_b"),
    }
    summary = pd.DataFrame({name: statistics(layer) for name, layer in layers.items()}).T
    for column in ["households", "under50k_households"]:
        if summary[column].nunique() != 1:
            raise AssertionError(f"Aggregation changed {column}")
    output.mkdir(parents=True, exist_ok=True)
    summary.to_csv(output / "summary.csv", float_format="%.4f")
    bg.drop(columns="geometry").to_csv(output / "block_groups.csv", index=False)
    fig, axes = plt.subplots(2, 2, figsize=(12, 11), constrained_layout=True)
    bounds = bg.total_bounds
    for (name, layer), ax in zip(layers.items(), axes.ravel()):
        layer.plot(column="share", ax=ax, cmap="viridis", vmin=0, vmax=1,
                   edgecolor="white", linewidth=0.15)
        ax.set(xlim=(bounds[0], bounds[2]), ylim=(bounds[1], bounds[3]),
               title=f"{name} | {len(layer)} zones")
        ax.set_axis_off()
    sm = plt.cm.ScalarMappable(cmap="viridis", norm=plt.Normalize(0, 1))
    fig.colorbar(sm, ax=axes.ravel().tolist(), shrink=0.65,
                 label="Share of households earning under $50,000")
    fig.suptitle("Same households, different geographic boundaries — San Francisco")
    fig.savefig(output / "income_maps.png", dpi=180)
    plt.close(fig)
    print(summary.round(2).to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--cache", type=Path, default=Path(".cache"))
    args = parser.parse_args()
    run(os.getenv("CENSUS_API_KEY"), args.output, args.cache)
