import os
import unittest

os.environ.setdefault('SUPABASE_URL', 'https://example.supabase.co')
os.environ.setdefault('SUPABASE_KEY', 'test-key-not-used')
os.environ.setdefault('FLASK_SECRET_KEY', 'test-only-quickrent-session-key-012345')
import app as quickrent


class HomeDiscoveryTests(unittest.TestCase):
    def test_home_restores_shared_map_without_eager_external_assets(self):
        html = quickrent.app.test_client().get('/customer/dashboard').get_data(as_text=True)
        self.assertIn('data-home-discovery', html)
        self.assertIn('id="minimap"', html)
        self.assertIn('/static/js/discovery.js', html)
        self.assertIn('/static/css/discovery.css', html)
        self.assertNotIn('unpkg.com/leaflet', html)
        self.assertLess(html.index('Find your kind of ride'), html.index('data-home-discovery'))

    def test_explore_still_uses_on_demand_map(self):
        html = quickrent.app.test_client().get('/customer/explore').get_data(as_text=True)
        self.assertIn('id="toggleMap"', html)
        self.assertNotIn('data-home-discovery', html)
        self.assertNotIn('unpkg.com/leaflet', html)
