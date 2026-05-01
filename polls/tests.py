from django.test import TestCase
from django.urls import reverse


class FlightManagerUiTests(TestCase):
    def test_flight_manager_loads(self):
        response = self.client.get(reverse("flight_manager"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Flight Manager")
        self.assertContains(response, "View and maintain flight records")

    def test_flight_manager_supports_placeholder_search(self):
        response = self.client.get(reverse("flight_manager"), {"search": "Remington"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Remington")
        self.assertContains(response, "Matches")
