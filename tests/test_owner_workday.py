import time
import unittest
from datetime import date
from unittest.mock import patch

from test_marketplace import DemoDB, quickrent
from marketplace import owner_agenda


class ShopWorkdayTests(unittest.TestCase):
    def setUp(self):
        quickrent.app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        self.client = quickrent.app.test_client()
        self.db = DemoDB()
        with self.client.session_transaction() as session:
            session.update(shop_owner={'user_id': 'owner-a'}, access_token='fixture-owner',
                           auth_expires=int(time.time()) + 300)

    def test_old_open_rental_survives_full_history_and_still_has_authorized_actions(self):
        original = self.db.data['bookings'][0]
        # The fake provider returns insertion order, with more than a full page of
        # newer, closed rows before the open request in the recent-activity query.
        self.db.data['bookings'] = [
            dict(original, id=f'c{i}', booking_ref=f'CLOSED-{i}', start_date='2026-12-25',
                 status='completed', payment_status='paid', total_amount=10)
            for i in range(155)
        ] + [original, dict(original, id='private', vehicle_id='out-of-scope', booking_ref='SECRET')]
        with patch.object(quickrent, 'user_database', return_value=self.db):
            page = self.client.get('/shop/dashboard')
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn('id="booking-booking-id"', html)
        self.assertIn('action="/shop/bookings/booking-id/status"', html)
        self.assertIn('Rental history (150)', html)
        self.assertIn('₹1,500.00', html)
        self.assertNotIn('SECRET', html)
        self.assertEqual(self.db.writes, [])

    def test_agenda_separates_requests_pickups_returns_and_out_of_window(self):
        def booking(key, status, start, end):
            return dict(id=key, vehicle_name='Scooter', status=status, start_date=start, end_date=end)

        cases = [booking('request', 'pending', '2027-01-01', '2027-01-02'),
                 booking('pickup', 'active', '2027-01-01', '2027-01-08'),
                 booking('late', 'overdue', '2026-12-25', '2026-12-31'),
                 booking('now', 'active', '2026-12-24', '2027-01-01'),
                 booking('outside', 'pending', '2027-01-09', '2027-02-01'),
                 booking('bad', 'pending', None, '2027-01-01')]
        groups = owner_agenda(cases, date(2027, 1, 1))
        events = {k: {(label, row['id']) for _, label, row in v} for k, v in groups.items()}
        self.assertEqual(events, {'Needs attention': {('Return follow-up', 'late')},
                                  'Today': {('Pickup', 'pickup'), ('Review pickup request', 'request'),
                                            ('Return', 'now')},
                                  'Next 7 days': {('Return', 'pickup')}})

    def test_fleet_search_metadata_scoped_and_guest_has_no_owner_data(self):
        with patch.object(quickrent, 'user_database', return_value=self.db):
            page = self.client.get('/shop/dashboard').get_data(as_text=True)
            guest = quickrent.app.test_client().get('/shop/dashboard').get_data(as_text=True)
        self.assertIn('data-fleet-status="available"', page)
        self.assertNotIn('Other Fleet', page)
        self.assertIn('id="fleet-controls" class="market-fields owner-fleet-controls" hidden', page)
        self.assertNotIn('data-fleet-name=', guest)
        self.assertNotIn('BK-TEST', guest)
