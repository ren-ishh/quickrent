import os
import re
import time
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault('SUPABASE_URL', 'https://example.supabase.co')
os.environ.setdefault('SUPABASE_KEY', 'test-key-not-used')
os.environ.setdefault('FLASK_SECRET_KEY', 'test-only-quickrent-session-key-012345')

from httpx import ReadTimeout

import app as quickrent
from marketplace import coordinates, distance_km, shop_slug, vehicle_fields


class Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.filters, self.cap, self.action = [], None, None

    def select(self, *args):
        return self

    def eq(self, key, value):
        self.filters.append(lambda row: str(row.get(key)) == str(value))
        return self

    def in_(self, key, values):
        self.filters.append(lambda row: str(row.get(key)) in {str(v) for v in values})
        return self

    def lte(self, key, ceiling):
        self.filters.append(lambda row: float(row.get(key, 0)) <= float(ceiling))
        return self

    def order(self, *args, **kwargs):
        return self

    def range(self, start, end):
        assert start == 0
        return self.limit(end+1)

    def limit(self, cap):
        self.cap = cap
        return self

    def insert(self, data):
        self.action = ('insert', data)
        return self

    def update(self, data):
        self.action = ('update', data)
        return self

    def execute(self):
        rows = [dict(row) for row in self.db.data.get(self.table, [])
                if all(f(row) for f in self.filters)]
        if self.action:
            self.db.writes.append((self.table, self.action, rows))
            return SimpleNamespace(data=rows)
        return SimpleNamespace(data=rows[:self.cap])


class DemoDB:
    def __init__(self):
        self.writes = []
        self.data = {
            'shop_profiles': [
                {'id':'shop-a','owner_id':'owner-a','slug':'local-garage','name':'Local Garage','city':'Pune',
                 'address':'Public Shop Street','description':'Owned by a local shop','latitude':18.52,
                 'longitude':73.85,'is_published':True},
                {'id':'shop-b','owner_id':'owner-b','slug':'private-shop','name':'Private Shop','city':'Pune',
                 'address':'Not public','is_published':False},
            ],
            'marketplace_vehicles': [
                {'id':'far','shop_id':'shop-a','name':'Far City Car','type':'car','status':'available',
                 'daily_rate':700,'latitude':19.08,'longitude':72.87},
                {'id':'near','shop_id':'shop-a','name':'Near City Scooter','type':'scooter','status':'available',
                 'daily_rate':300, 'latitude':18.52,'longitude':73.85},
            ],
            'vehicles': [
                {'id':'near','shop_id':'shop-a','name':'Near City Scooter','type':'scooter','status':'available',
                 'daily_rate':300},
                {'id':'out-of-scope','shop_id':'shop-b','name':'Other Fleet','type':'car','status':'available',
                 'daily_rate':700},
            ],
            'marketplace_shop_ratings':[{'shop_id':'shop-a','rating_avg':4.8,'rating_count':32}],
            'marketplace_vehicle_ratings':[{'shop_id':'shop-a','vehicle_id':'near','rating_avg':5,'rating_count':2}],
            'verified_rental_reviews':[{'shop_id':'shop-a','vehicle_id':'near','rating':5,
                                       'comment':'Clear pickup instructions.','verified_at':'2026-12-18T00:00:00Z',
                                       'customer_id':'DO-NOT-SEND'}],
            'bookings': [
                {'id':'booking-id','customer_id':'rider-id','vehicle_id':'near','booking_ref':'BK-TEST',
                 'start_date':'2026-12-20','end_date':'2026-12-21','status':'pending',
                 'payment_status':'pending','total_amount':300,'pickup_location':'Train station'},
            ],
        }

    def table(self, table):
        return Query(self, table)


class MarketplaceTests(unittest.TestCase):
    def setUp(self):
        quickrent.app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        self.client = quickrent.app.test_client()
        self.db = DemoDB()

    def owner(self):
        with self.client.session_transaction() as sess:
            sess['shop_owner'] = {'user_id':'owner-a'}
            sess['access_token'] = 'owner-jwt'
            sess['auth_expires'] = int(time.time()) + 300
            sess['marketplace_form_token'] = 'valid-form-token'

    def renter(self):
        with self.client.session_transaction() as sess:
            sess['customer'] = {'id':'rider-id','name':'Sample','email':'sample@example.test'}
            sess['access_token'] = 'rider-jwt'
            sess['auth_expires'] = int(time.time()) + 300

    def test_supabase_clients_initialize_without_sharing_customer_credentials(self):
        # Build the real SDK clients and query objects, without making network calls.
        with patch.object(quickrent, 'SUPABASE_URL', 'https://example.supabase.co'), patch.object(
                quickrent, 'SUPABASE_KEY', 'public-fixture'), quickrent.app.test_request_context('/'):
            quickrent.session['access_token'] = 'rider-fixture'
            account = quickrent.user_database()
            catalog = quickrent.public_database()
            self.assertFalse(account.options.persist_session)
            self.assertIsNot(account, catalog)
            rpc = account.rpc('quickrent_rider_account', {'rider_name':'Customer'})
            shops = catalog.table('shop_profiles').select('id').eq('is_published', True).order('id').range(0,499)
            self.assertEqual(rpc.request.headers['Authorization'], 'Bearer rider-fixture')
            self.assertEqual(shops.request.headers['Authorization'], 'Bearer public-fixture')

    @patch('local_shops.nearby', return_value=[])
    @patch('local_shops.resolve_area', return_value=((18.52,73.85),'Pune'))
    def test_explore_lists_only_published_stores_and_links_to_their_fleet(self, resolve, nearby):
        with patch.object(quickrent, 'public_database', return_value=self.db):
            for query in ['all=1','area=pune','area=Public+Shop','lat=18.52&lng=73.85']:
                response = self.client.get('/api/customer/nearby-shops?' + query)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(b'owner-a', response.data)
                self.assertNotIn(b'Private Shop', response.data)
                self.assertEqual([shop['url'] for shop in response.json['items']], ['/shops/local-garage'])
            self.assertEqual(self.client.get('/api/customer/nearby-shops?lat=1&lng=2').json['items'], [])
            self.assertEqual(self.client.get('/api/customer/nearby-shops?lat=nan&lng=2').status_code,400)
            self.assertEqual(self.client.get('/api/customer/nearby-shops?lng=2').status_code,400)

    @patch('local_shops.nearby', return_value=[])
    def test_landmark_centers_existing_shops_only(self, nearby):
        with patch.object(quickrent, 'public_database', return_value=self.db), patch(
            'local_shops.resolve_area', return_value=((18.51,73.85),'Station')):
            data = self.client.get('/api/customer/nearby-shops?area=Station').json
            self.assertAlmostEqual(data['items'][0]['distance_km'], 1.112,places=3)
            self.assertEqual(data['items'][0]['name'], 'Local Garage')
            self.db.data['shop_profiles'] = []
            self.assertEqual(self.client.get('/api/customer/nearby-shops?area=Station').json['items'], [])

    def test_email_code_creates_rider_session_and_returns_to_selected_vehicle(self):
        url = '/customer/verify?vehicle_id=near'
        provider = MagicMock()
        provider.auth.verify_otp.return_value = SimpleNamespace(
            user=SimpleNamespace(id='verified-user'),
            session=SimpleNamespace(access_token='rider-token', expires_at=int(time.time())+600))
        provider.rpc.return_value.execute.return_value = SimpleNamespace(
            data={'id':'rider-id', 'name':'Customer', 'email':'rider@example.test'})
        with patch.object(quickrent, 'new_supabase', return_value=provider):
            token = re.search(rb'name="form_token" value="([^"]+)"', self.client.get(url).data)[1].decode()
            info = dict(form_token=token, name='Customer', email='rider@example.test')
            self.assertEqual(self.client.post(url, data=info).status_code, 302)
            provider.auth.sign_in_with_otp.assert_called_once_with({'email':info['email']})
            self.assertEqual(self.client.post(url, data=dict(form_token=token,code='x')).status_code,400)
            provider.auth.verify_otp.assert_not_called()
            response = self.client.post(url, data=dict(form_token=token, code='123456',
                                                        email='other@example.test', name='Changed'))
            self.assertEqual(response.location, '/customer/vehicles?vehicle_id=near')
            provider.auth.verify_otp.assert_called_once_with(
                {'email':'rider@example.test', 'token':'123456', 'type':'email'})
            provider.postgrest.auth.assert_called_once_with('rider-token')
            provider.rpc.assert_called_once_with('quickrent_rider_account', {'rider_name':'Customer'})
            with self.client.session_transaction() as sess:
                self.assertNotIn('rider_verification', sess)
                self.assertEqual(sess['customer']['id'], 'rider-id')
                self.assertNotIn('user', sess)

    def test_unverified_guests_cannot_book_or_request_a_code_without_the_form(self):
        with patch.object(quickrent,'new_supabase') as provider:
            self.assertEqual(self.client.post('/customer/verify',data={'email':'rider@example.test'}).status_code,400)
            self.assertEqual(self.client.post('/api/customer/bookings/create',json={'vehicle_id':'near'}).status_code,401)
            provider.assert_not_called()

    def test_local_directions_never_grant_booking_access(self):
        place = dict(name='Outside rental',kind='Car rental',lat=18.519,lng=73.85,source='openstreetmap')
        with patch('local_shops.nearby', return_value=[place]), patch.object(
                quickrent,'public_database',return_value=self.db):
            response = self.client.get('/api/customer/nearby-shops?lat=18.52&lng=73.85')
            shop, local = response.json['items']
            self.assertEqual(shop['url'],'/shops/local-garage')
            self.assertEqual(local['name'],place['name'])
            self.assertNotIn('url',local)
            with patch.object(quickrent,'public_database',side_effect=ReadTimeout('unavailable')):
                result=self.client.get('/api/customer/nearby-shops?lat=18.52&lng=73.85')
                self.assertEqual(result.status_code,200)
                self.assertEqual(result.json['items'],[local])

    @patch('local_shops.nearby', return_value=None)
    def test_area_search_can_recover_after_provider_or_directory_failure(self, nearby):
        with patch.object(quickrent,'public_database',return_value=self.db), patch(
                'local_shops.resolve_area', side_effect=ValueError):
            self.assertEqual(self.client.get('/api/customer/nearby-shops?area=Unknown').status_code,503)
            self.assertEqual(self.client.get('/api/customer/nearby-shops?area=Pune').status_code,200)
        with patch.object(quickrent,'public_database',side_effect=ReadTimeout('unavailable')):
            self.assertEqual(self.client.get('/api/customer/nearby-shops?all=1').status_code,503)

    def test_store_link_resumes_checkout_with_published_pickup(self):
        with patch.object(quickrent, 'public_database', return_value=self.db):
            response = self.client.get('/customer/vehicles?vehicle_id=near')
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'const RIDER_VERIFIED = false', response.data)
        self.assertEqual(self.client.get('/customer/verify?vehicle_id=near').status_code, 200)
        with self.client.session_transaction() as sess:
            self.assertEqual(sess['rider_destination'], ['customer_vehicles', 'near'])
        self.renter()
        with patch.object(quickrent, 'public_database', return_value=self.db):
            response = self.client.get('/customer/vehicles?vehicle_id=near')
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'Local Garage', response.data)
            self.assertNotIn(b'Far City Car', response.data)
            self.assertNotIn(b'overpass', response.data)

    def test_marketplace_sorts_nearby_and_uses_verified_aggregate(self):
        with patch.object(quickrent, 'public_database', return_value=self.db):
            r = self.client.get('/browse?city=Pune&lat=18.52&lng=73.85')
            self.assertEqual(r.status_code, 200)
            self.assertLess(r.data.index(b'Near City Scooter'), r.data.index(b'Far City Car'))
            self.assertIn(b'32 verified reviews', r.data)
            self.assertNotIn(b'Private Shop', r.data)
            only = self.client.get('/browse?type=scooter')
            self.assertIn(b'Near City Scooter', only.data)
            self.assertNotIn(b'Far City Car', only.data)

    def test_catalog_search_matches_keywords_and_honors_the_budget(self):
        with patch.object(quickrent, 'public_database', return_value=self.db):
            r = self.client.get('/browse?q=LOcal+scooter&max_rate=400&sort=price_low')
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'Near City Scooter', r.data)
        self.assertNotIn(b'Far City Car', r.data)
        self.assertIn(b'value="400"', r.data)

    def test_catalog_has_stable_price_and_verified_rating_sort(self):
        with patch.object(quickrent, 'public_database', return_value=self.db):
            expensive = self.client.get('/browse?sort=price_high')
            rated = self.client.get('/browse?sort=rating&max_rate=NaN')
        self.assertLess(expensive.data.index(b'Far City Car'), expensive.data.index(b'Near City Scooter'))
        self.assertLess(rated.data.index(b'Near City Scooter'), rated.data.index(b'Far City Car'))

    def test_unpublished_shop_and_customer_identity_stay_private(self):
        with patch.object(quickrent, 'public_database', return_value=self.db):
            hidden = self.client.get('/shops/private-shop')
            self.assertEqual(hidden.status_code, 404)
            shop = self.client.get('/shops/local-garage')
            self.assertEqual(shop.status_code, 200)
            self.assertIn(b'Clear pickup instructions.', shop.data)
            self.assertNotIn(b'DO-NOT-SEND', shop.data)

    def test_vehicle_page_lists_only_reviews_for_that_vehicle(self):
        with patch.object(quickrent, 'public_database', return_value=self.db):
            near = self.client.get('/vehicle/near')
            far = self.client.get('/vehicle/far')
        self.assertEqual(near.status_code, 200)
        self.assertIn(b'Clear pickup instructions.', near.data)
        self.assertIn(b'Verified reviews for this vehicle', near.data)
        self.assertNotIn(b'DO-NOT-SEND', near.data)
        self.assertEqual(far.status_code, 200)
        self.assertNotIn(b'Clear pickup instructions.', far.data)

    def test_shop_registration_preserves_password_and_requests_verified_onboarding(self):
        token = re.search(rb'name="form_token" value="([^"]+)"',self.client.get('/shop/register').data)[1].decode()
        client = MagicMock()
        data = {'form_token':token, 'name':'Owner Name', 'email':'owner@example.test',
                'shop_name':'Local Garage','city':'Pune','address':'Public Shop Street',
                'latitude':'18.52','longitude':'73.85','password':' good test ','confirm':' good test '}
        with patch.object(quickrent, 'new_supabase', return_value=client):
            response = self.client.post('/shop/register',data=data)
        self.assertEqual(response.status_code,302)
        sent = client.auth.sign_up.call_args.args[0]
        self.assertEqual(sent['password'],' good test ')
        self.assertEqual(sent['options']['data']['quickrent_storefront']['name'],'Local Garage')
        self.assertNotIn('role',sent['options']['data'])
        with self.client.session_transaction() as sess:
            self.assertNotIn('shop_owner',sess)

    def test_verified_shop_owner_is_not_admitted_to_staff_dashboard(self):
        token = re.search(rb'name="form_token" value="([^"]+)"', self.client.get('/login').data)[1].decode()
        client = MagicMock()
        client.auth.sign_in_with_password.return_value = SimpleNamespace(
            user=SimpleNamespace(id='owner-a',user_metadata={}),
            session=SimpleNamespace(access_token='owner-jwt',expires_at=int(time.time())+300),
        )
        client.table.return_value.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(
            data=[{'role':'owner','customer_id':None}])
        with patch.object(quickrent,'SUPABASE_SERVICE_ROLE_KEY',None), patch.object(
            quickrent,'new_supabase',return_value=client), patch.object(
            quickrent,'complete_owner_setup',return_value={'id':'shop-a'}):
            r=self.client.post('/login',data={'form_token':token,'email':'owner@example.test','password':'owner test'})
        self.assertEqual(r.location,'/shop/dashboard')
        self.assertEqual(self.client.get('/customers').location,'/login')
        with self.client.session_transaction() as sess:
            self.assertEqual(sess['shop_owner']['shop_id'],'shop-a')
            self.assertNotIn('user',sess)

    def test_owner_workspace_filters_bookings_and_rejects_another_shop_vehicle(self):
        self.owner()
        with patch.object(quickrent, 'user_database', return_value=self.db):
            page = self.client.get('/shop/dashboard')
            self.assertEqual(page.status_code, 200)
            self.assertIn(b'BK-TEST', page.data)
            self.assertNotIn(b'Other Fleet', page.data)
            self.assertEqual(self.client.get('/shop/vehicles/out-of-scope/edit').status_code, 404)
            valid = self.client.post('/shop/vehicles/new', data={
                'form_token':'valid-form-token','name':'New scooter','type':'scooter',
                'brand':'Test','daily_rate':'400','status':'available',
            })
        self.assertEqual(valid.status_code,302)
        self.assertEqual(self.db.writes[0][1][1]['shop_id'],'shop-a')

    def test_owner_status_requires_explicit_confirmation(self):
        self.owner()
        data = {'form_token': 'valid-form-token', 'action': 'accept'}
        for outcome, message in (
            (True, b'Booking status updated.'),
            (False, b'This booking is no longer available for that change.'),
            (None, b'Could not confirm the change.'),
            (ReadTimeout('synthetic connection failure'), b'Could not confirm the change.'),
        ):
            with self.subTest(outcome=outcome), patch.object(quickrent, 'user_database', return_value=self.db):
                self.db.rpc = MagicMock()
                execute = self.db.rpc.return_value.execute
                if isinstance(outcome, Exception):
                    execute.side_effect = outcome
                else:
                    execute.return_value = SimpleNamespace(data=outcome)
                response = self.client.post('/shop/bookings/booking-id/status', data=data, follow_redirects=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, response.data)
                if outcome is not True:
                    self.assertNotIn(b'Booking status updated.', response.data)
                self.db.rpc.assert_called_once_with('shop_set_booking_status',
                                                    {'booking_id': 'booking-id', 'requested_status': 'active'})

    def test_review_requires_the_riders_own_completed_booking(self):
        payload = {'booking_id': 'booking-id', 'rating': 5, 'comment': ' Great pickup '}
        route = '/api/customer/review/submit'
        self.owner()
        with patch.object(quickrent, 'db', self.db), patch.object(quickrent, 'user_database', return_value=self.db):
            self.assertEqual(self.client.post(route, json=payload).status_code, 401)
        self.client = quickrent.app.test_client()
        self.renter()
        booking = self.db.data['bookings'][0]
        with patch.object(quickrent, 'db', self.db), patch.object(quickrent, 'user_database') as writer:
            self.assertEqual(self.client.post(route, json=payload).status_code, 404)
            booking.update(status='completed', customer_id='another-rider')
            self.assertEqual(self.client.post(route, json=payload).status_code, 404)
            writer.assert_not_called()
            booking['customer_id'] = 'rider-id'
            r = self.client.post(route, json=dict(payload, vehicle_id='ignored-client-vehicle'))
            self.assertEqual(r.status_code, 200)
            writer.return_value.table.assert_called_once_with('reviews')
            writer.return_value.table.return_value.insert.assert_called_once_with({
                'customer_id': 'rider-id', 'vehicle_id': 'near', 'booking_id': 'booking-id',
                'rating': 5, 'comment': 'Great pickup',
            })

    def test_managed_booking_uses_atomic_rpc_and_never_uses_browser_price(self):
        self.renter()
        gateway=MagicMock()
        gateway.rpc.return_value.execute.return_value = SimpleNamespace(data={'success':True,'booking_ref':'BK-TEST','total_amount':600})
        day=date.today()+timedelta(days=4)
        with patch.object(quickrent,'db',self.db),patch.object(quickrent,'user_database',return_value=gateway):
            r=self.client.post('/api/customer/bookings/create',json={
                'vehicle_id':'near','start_date':day.isoformat(),'end_date':(day+timedelta(days=2)).isoformat(),
                'pickup_location':'Public Station','dropoff_location':'Airport','pickup_latitude':18.52,
                'pickup_longitude':73.85,'dropoff_latitude':18.55,'dropoff_longitude':73.88,'distance_km':7,
                'total_amount':1,
            })
        self.assertEqual(r.status_code,201, r.get_data(as_text=True))
        self.assertEqual(r.get_json()['total_amount'],600)
        self.assertEqual(gateway.rpc.call_args.args[0],'create_marketplace_booking')
        self.assertNotIn('total_amount',gateway.rpc.call_args.args[1]['route'])
        self.assertFalse(self.db.writes)

    def test_unenabled_marketplace_cannot_register_with_provider(self):
        with patch.dict(quickrent.app.config, {'MARKETPLACE_ENABLED':False}), patch.object(
            quickrent, 'new_supabase'
        ) as provider:
            home = self.client.get('/browse')
            self.assertEqual(home.status_code, 200)
            self.assertIn(b'The vehicle catalog is temporarily unavailable', home.data)
            self.assertEqual(self.client.post('/shop/register', data={'email':'owner@example.test'}).status_code, 503)
            self.assertEqual(self.client.get('/shops/local-garage').status_code, 404)
        provider.assert_not_called()

    def test_reject_nonfinite_coordinates_and_prices(self):
        with self.assertRaises(ValueError):
            coordinates({'latitude':'NaN','longitude':'73'})
        with self.assertRaises(ValueError):
            vehicle_fields({'name':'Test','type':'scooter','daily_rate':'NaN'})
        self.assertEqual(shop_slug('★','abcdef123456abcdef'), 'rental-shop-abcdef123456')
        self.assertAlmostEqual(distance_km((18.52,73.85),(18.52,73.85)),0)


if __name__ == '__main__':
    unittest.main()
