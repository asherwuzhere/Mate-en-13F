import unittest
import geopandas as gpd
from shapely.geometry import box
from income_maps import add_share, aggregate, statistics


class AggregationTests(unittest.TestCase):
    def test_totals_and_smoothing(self):
        data = add_share(gpd.GeoDataFrame({
            "group": ["a", "a", "b", "b"],
            "households": [100, 100, 100, 100],
            "under50k": [0, 100, 0, 100],
        }, geometry=[box(i, 0, i+1, 1) for i in range(4)], crs=26910))
        fine, coarse = statistics(data), statistics(aggregate(data, "group"))
        self.assertEqual(fine["households"], coarse["households"])
        self.assertEqual(fine["under50k_households"], coarse["under50k_households"])
        self.assertAlmostEqual(fine["city_share_pct"], 50)
        self.assertAlmostEqual(coarse["city_share_pct"], 50)
        self.assertAlmostEqual(fine["between_zone_sd_pp"], 50)
        self.assertAlmostEqual(coarse["between_zone_sd_pp"], 0)


if __name__ == "__main__":
    unittest.main()
