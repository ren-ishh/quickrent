import os
import unittest
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs
os.environ.setdefault('SUPABASE_URL','https://example.supabase.co')
os.environ.setdefault('SUPABASE_KEY','test-only')
os.environ.setdefault('FLASK_SECRET_KEY','test-only-quickrent-session-key-012345')
import app as quickrent
import shop_profiles
import local_shops

class DirectoryProfiles(unittest.TestCase):
    def setUp(self):
        quickrent.app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        self.client=quickrent.app.test_client()
        self.external=dict(name='Fixture Rentals', source='google',kind='Car rental',
                           address='Fixture Street',lat=31.2528,lng=75.6957,
                           place_id='fixture-place',rating=4.5,review_count=12,open_now=True,
                           phone='+911234567890',website='https://shop.example.test/',
                           attributions=['Fixture Maps Data'],distance_km=0.123,
                           customer_id='PRIVATE-ID',daily_rate=999)
    def token(self,row):
        with quickrent.app.test_request_context():
            return shop_profiles.attach_profile_token(row)['profile_token']

    def test_app_banner_matches_actual_explore_page_and_keeps_catalog_link(self):
        home=self.client.get('/customer/dashboard')
        self.assertIn(b'href="/customer/explore" class="hero-action"',home.data)
        page=self.client.get('/customer/explore')
        self.assertIn(b'id="shopAreaQuery"',page.data)
        self.assertIn(b'All vehicles',page.data)

    def test_search_returns_transient_token_and_profile_does_not_fake_inventory(self):
        with patch.object(quickrent,'public_database',side_effect=RuntimeError('fixture')), \
             patch.object(local_shops,'nearby',return_value=[self.external]):
            result=self.client.get('/api/customer/nearby-shops?area=Lawgate')
        self.assertEqual(result.status_code,200)
        token=result.json['items'][0]['profile_token']
        with quickrent.app.test_request_context():
            payload=shop_profiles._serializer().loads(token)
        for field in ('distance_km','customer_id','daily_rate'):
            self.assertNotIn(field,payload)
        page=self.client.post('/customer/shop-details', data={'profile_token':token},
                              headers={'Sec-Fetch-Site':'same-origin'})
        self.assertEqual(page.status_code,200)
        self.assertIn(b'Fixture Rentals',page.data)
        self.assertIn(b'Google Maps',page.data)
        self.assertIn(b'Fixture Maps Data',page.data)
        self.assertIn(b'Open when searched',page.data)
        self.assertIn(b'tel:+911234567890',page.data)
        self.assertIn(b'vehicle availability and prices are not verified',page.data)
        self.assertNotIn(b'PRIVATE-ID',page.data)
        self.assertNotIn('₹999'.encode(),page.data)
        self.assertEqual(page.headers['Cache-Control'],'no-store')

    def test_invalid_and_expired_tokens_fail_and_registered_shop_has_no_external_token(self):
        token=self.token(self.external)
        for value in (token+'x','', 'x'*12001):
            response=self.client.post('/customer/shop-details',data={'profile_token':value})
            self.assertEqual(response.status_code,400)
            self.assertNotIn(b'Fixture Rentals',response.data)
        with patch.object(shop_profiles,'MAX_AGE',-1):
            self.assertEqual(self.client.post('/customer/shop-details',data={'profile_token':token}).status_code,400)
        with quickrent.app.test_request_context():
            result=shop_profiles.attach_profile_token(dict(self.external,source='quickrent',url='/shops/fixture'))
        self.assertNotIn('profile_token',result)

    def test_imprecise_address_and_untrusted_contact_not_linked(self):
        token=self.token(dict(self.external,source='overture',area='Law Gate',website='javascript:alert(1)',phone='not-a-phone'))
        response=self.client.post('/customer/shop-details',data={'profile_token':token})
        self.assertEqual(response.status_code,200)
        self.assertIn(b'Exact pickup point is not confirmed',response.data)
        self.assertIn(b'Find on Google Maps',response.data)
        self.assertNotIn(b'destination=31.2528',response.data)
        self.assertNotIn(b'javascript:alert',response.data)
        self.assertNotIn(b'tel:not-a-phone',response.data)
        self.assertIn(b'Overture Maps',response.data)

    def test_cross_origin_form_is_denied(self):
        response=self.client.post('/customer/shop-details',data={'profile_token':self.token(self.external)},
                                  headers={'Sec-Fetch-Site':'cross-site'})
        self.assertEqual(response.status_code,403)
