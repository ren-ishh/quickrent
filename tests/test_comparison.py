"""Comparison is guest-friendly, authoritative and bounded; no writes."""
import os
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault('SUPABASE_URL', 'https://example.supabase.co')
os.environ.setdefault('SUPABASE_KEY', 'test-key-not-used')
os.environ.setdefault('FLASK_SECRET_KEY', 'test-only-quickrent-session-key-012345')
import app as quickrent
from test_marketplace import DemoDB


class CompareTest(unittest.TestCase):
    def setUp(self):
        quickrent.app.config.update(TESTING=True, MARKETPLACE_ENABLED=True, SESSION_COOKIE_SECURE=False)
        self.client = quickrent.app.test_client()
        self.db = DemoDB()

    def test_guest_comparison_fresh_rates_verified_ratings_and_no_writes(self):
        with patch.object(quickrent, 'public_database', return_value=self.db), patch.object(
            quickrent, 'db', MagicMock()
        ) as private:
            response = self.client.get('/compare?vehicle=near&vehicle=far&days=3')
        private.table.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Near City Scooter', response.data)
        self.assertIn(b'Far City Car', response.data)
        self.assertIn('₹900.00'.encode(), response.data)
        self.assertIn('₹2,100.00'.encode(), response.data)
        self.assertIn(b'Lowest listed estimate', response.data)
        self.assertIn(b'2 verified reviews', response.data)
        self.assertEqual(self.db.writes, [])
        # No stale price stored in the browser determines the estimate.
        self.db.data['marketplace_vehicles'][1]['daily_rate'] = 400
        with patch.object(quickrent, 'public_database', return_value=self.db):
            response = self.client.get('/compare?vehicle=near&vehicle=far&days=3')
        self.assertIn('₹1,200.00'.encode(), response.data)
        self.assertNotIn('₹900.00'.encode(), response.data)

    def test_unpublished_and_missing_vehicle_not_exposed(self):
        self.db.data['marketplace_vehicles'].append(dict(id='hidden',shop_id='shop-b',
                                                       name='Private inventory',daily_rate=9,status='available'))
        self.db.data['marketplace_vehicles'][0]['status']='rented'
        with patch.object(quickrent, 'public_database', return_value=self.db):
            response = self.client.get('/compare?vehicle=hidden&vehicle=far&vehicle=gone')
        self.assertEqual(response.status_code,200)
        self.assertNotIn(b'Private inventory',response.data)
        self.assertIn(b'2 selected vehicles are no longer publicly listed',response.data)
        self.assertIn(b'Currently unavailable',response.data)
        self.assertNotIn(b'Lowest listed estimate',response.data)

    def test_invalid_inputs_rejected_and_empty_not_queried(self):
        with patch.object(quickrent,'public_database') as gateway:
            for query in ('?vehicle=a&vehicle=b&vehicle=c&vehicle=d','?vehicle=../admin',
                          '?vehicle=near&days=91','?vehicle=near&days=0','?vehicle=near&days=nan'):
                self.assertEqual(self.client.get('/compare'+query).status_code,400,query)
            self.assertEqual(self.client.get('/compare').status_code,200)
            gateway.assert_not_called()

    def test_public_pickup_directions_use_only_the_published_shop_coordinates(self):
        with patch.object(quickrent, 'public_database', return_value=self.db):
            page = self.client.get('/vehicle/near')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Directions to pickup point', page.data)
        self.assertIn(b'destination=18.52,73.85', page.data)
        self.assertNotIn(b'origin=', page.data)

    def test_outage_returns_retryable_selection(self):
        bad=MagicMock()
        bad.table.side_effect=RuntimeError('fixture private detail')
        with patch.object(quickrent,'public_database',return_value=bad), self.assertLogs(quickrent.app.logger,'ERROR'):
            response=self.client.get('/compare?vehicle=near&vehicle=far&days=2')
        self.assertEqual(response.status_code,503)
        self.assertIn(b'Comparison is temporarily unavailable',response.data)
        self.assertIn(b'name="vehicle" value="near"',response.data)
        self.assertNotIn(b'fixture private detail',response.data)


if __name__=='__main__':
    unittest.main()
