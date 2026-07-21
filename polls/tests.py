from django.db import connection
from django.test import TestCase
from django.urls import reverse

from .views import _ensure_flight_schema, _seed_flight_schema


class FlightManagerUiTests(TestCase):
    def setUp(self):
        _ensure_flight_schema()
        _seed_flight_schema()

    def test_flight_manager_loads_from_named_and_short_urls(self):
        response = self.client.get(reverse("flight_manager"))
        short_response = self.client.get(reverse("flight_manager_home"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(short_response.status_code, 200)
        self.assertContains(response, "Flight Manager")
        self.assertContains(response, "View and maintain flight records")

    def test_flight_manager_searches_seeded_data(self):
        response = self.client.get(reverse("flight_manager"), {"search": "Remington"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Remington")
        self.assertContains(response, "Matches")

    def test_flight_manager_supports_range_search(self):
        response = self.client.get(
            reverse("flight_manager"),
            {"search": "2024-01-01..2024-12-31", "page_size": 10},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "2024")
        self.assertContains(response, "Matches")

    def test_add_update_and_delete_flight(self):
        add_response = self.client.post(
            reverse("flight_manager"),
            {
                "action": "add_flight",
                "flight_id": "1001",
                "date": "2026-07-21",
                "location": "Waterman",
                "camera": "djixt2",
                "project": "CANOPYSCAN",
                "output_id": "1001",
                "geo_id": "1001",
                "measurement_id": "1001",
                "shape_id": "1001",
                "raw_id": "1001",
            },
        )

        self.assertEqual(add_response.status_code, 200)
        self.assertContains(add_response, "Flight 1001 added successfully.")
        self.assertEqual(self._flight_location(1001), "Waterman")

        update_response = self.client.post(
            reverse("flight_manager"),
            {
                "action": "update_flight",
                "flight_id": "1001",
                "date": "2026-07-22",
                "location": "ACRE",
                "camera": "flirc5",
                "project": "STRESSMAP",
                "output_id": "1001",
                "geo_id": "1001",
                "measurement_id": "1001",
                "shape_id": "1001",
                "raw_id": "1001",
            },
        )

        self.assertEqual(update_response.status_code, 200)
        self.assertContains(update_response, "Flight 1001 updated successfully.")
        self.assertEqual(self._flight_location(1001), "ACRE")

        delete_response = self.client.post(
            reverse("flight_manager"),
            {"action": "delete_flight", "delete_flight_id": "1001"},
        )

        self.assertEqual(delete_response.status_code, 200)
        self.assertContains(delete_response, "Flight 1001 deleted successfully.")
        self.assertIsNone(self._flight_location(1001))

    def test_invalid_flight_form_is_reported(self):
        response = self.client.post(
            reverse("flight_manager"),
            {
                "action": "add_flight",
                "flight_id": "abc",
                "date": "07/21/2026",
                "location": "",
                "camera": "djixt2",
                "project": "CANOPYSCAN",
                "output_id": "1001",
                "geo_id": "1001",
                "measurement_id": "1001",
                "shape_id": "1001",
                "raw_id": "1001",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Location is required.")
        self.assertContains(response, "Date must use YYYY-MM-DD format.")
        self.assertContains(response, "Flight ID must be a whole number.")

    def _flight_location(self, flight_id):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT Location FROM Flights WHERE Flight_ID = %s",
                [flight_id],
            )
            row = cursor.fetchone()
        return row[0] if row else None
