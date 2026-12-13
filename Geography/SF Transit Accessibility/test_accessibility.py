import unittest
from datetime import date
import numpy as np
import pandas as pd
from accessibility import active_services, earliest_arrivals, seconds


class RoutingTests(unittest.TestCase):
    def test_calendar_exception(self):
        calendar = pd.DataFrame([{"service_id":"weekday", "start_date":"20260101",
                                  "end_date":"20261231", "monday":"1"}])
        exceptions = pd.DataFrame([{"service_id":"weekday", "date":"20261214", "exception_type":"2"},
                                   {"service_id":"special", "date":"20261214", "exception_type":"1"}])
        self.assertEqual(active_services(calendar, exceptions, date(2026,12,14)), {"special"})

    def test_wait_transfer_and_stay_aboard(self):
        # Departure, arrival, trip, sequence, origin, destination, pickup, dropoff
        connections = [(100,200,"a",0,0,1,True,True),
                       (210,300,"a",1,1,2,False,True),
                       (250,400,"b",0,1,3,True,True),
                       (260,420,"c",0,1,3,True,True)]
        arrival = earliest_arrivals(connections, [[],[],[],[]], [(0,0)], 90, 500)
        np.testing.assert_allclose(arrival, [90,200,300,420])

    def test_no_board_after_departure(self):
        arrival = earliest_arrivals([(100,200,"a",0,0,1,True,True)],
                                    [[],[]], [(0,20)],90,500)
        self.assertTrue(np.isinf(arrival[1]))

    def test_walk_transfer(self):
        connections = [(100,200,"a",0,0,1,True,True),
                       (280,350,"b",0,2,3,True,True)]
        arrival = earliest_arrivals(connections, [[],[(2,20)],[],[]], [(0,0)],90,500)
        self.assertEqual(arrival[3],350)

    def test_gtfs_midnight(self):
        self.assertEqual(seconds("25:15:00"),90900)


if __name__ == "__main__":
    unittest.main()
