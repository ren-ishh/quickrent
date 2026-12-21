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

    def is_(self, key, value):
        self.filters.append(lambda row: value == 'null' and row.get(key) is None)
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
        self.cap = end + 1
        return self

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
        if table == 'shop_verified_reviews':
            table = 'verified_rental_reviews'
        return Query(self, 'shop_profiles' if table == 'marketplace_shops' else table)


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

    def test_vehicle_prices_match_whole_rupee_storage(self):
        fields = {'name':'City bike','type':'bike','status':'available','daily_rate':'850.00'}
        self.assertEqual(vehicle_fields(fields)['daily_rate'], 850)
        with self.assertRaisesRegex(ValueError, 'whole rupees'):
            vehicle_fields(dict(fields, daily_rate='850.50'))

    def test_home_keeps_two_roles_and_public_explore(self):
        home = self.client.get('/')
        self.assertIn(b'href="/shop/dashboard">Shop Owner', home.data)
        self.assertNotIn(b'Admin Panel', home.data)
        self.assertEqual(self.client.get('/customer/explore').status_code, 200)
        self.assertEqual(self.client.get('/vehicles').location, '/login')

    def test_explore_links_only_published_shop_to_rider_flow(self):
        external = dict(name='Other Rentals', address='Station', lat=18.521, lng=73.85,
                        source='openstreetmap', kind='Car rental')
        with patch.object(quickrent, 'public_database', return_value=self.db), patch.object(
                quickrent.local_shops, 'nearby', return_value=[external]):
            page = self.client.post('/api/customer/nearby-shops', data={'lat':'18.52','lng':'73.85'})
            registered, other = page.json['items']
            self.assertEqual(registered['url'], '/shops/local-garage')
            self.assertNotIn('owner_id', registered)
            self.assertNotIn('url', other)
            self.assertIn(b'Near City Scooter', self.client.get(registered['url']).data)

    def test_shop_button_scopes_existing_staff_owned_store(self):
        entry = self.client.get('/shop/sign-in', follow_redirects=True)
        token = re.search(rb'name="form_token" value="([^"]+)"', entry.data)[1].decode()
        identity = MagicMock()
        identity.auth.sign_in_with_password.return_value = SimpleNamespace(
            user=SimpleNamespace(id='owner-a', user_metadata={}),
            session=SimpleNamespace(access_token='shop-jwt', expires_at=int(time.time()) + 300))
        self.db.data['profiles'] = [{'id':'owner-a', 'role':'admin'}]
        identity.table.side_effect = self.db.table
        with patch.object(quickrent, 'new_supabase', return_value=identity), patch.object(
                quickrent, 'SUPABASE_SERVICE_ROLE_KEY', 'server-test'), patch.object(
                quickrent, 'db', self.db), patch.object(quickrent, 'user_database', return_value=self.db):
            page = self.client.post('/login', data={'form_token':token, 'email':'shop@example.test',
                                    'password':'test-only'}, follow_redirects=True)
            self.assertIn(b'BK-TEST', page.data)
            self.assertNotIn(b'Private Shop', page.data)
            self.assertEqual(self.client.get('/dashboard').location, '/login')
            self.assertEqual(self.client.post('/api/customers/add', json={}).status_code, 401)
            with self.client.session_transaction() as sess:
                self.assertEqual(sess['shop_owner']['shop_id'], 'shop-a')
                self.assertNotIn('user', sess)

    def test_rider_login_ignores_owner_metadata_with_server_lookup(self):
        token = re.search(rb'name="form_token" value="([^"]+)"', self.client.get('/customer/login').data)[1].decode()
        identity = MagicMock()
        identity.auth.sign_in_with_password.return_value = SimpleNamespace(
            user=SimpleNamespace(id='person', user_metadata={'quickrent_storefront':{}, 'role':'owner'}),
            session=SimpleNamespace(access_token='rider-jwt', expires_at=int(time.time()) + 300))
        self.db.data['profiles'] = [{'id':'person','role':'customer','customer_id':'rider-id'}]
        self.db.data['customers'] = [{'id':'rider-id','name':'Rider','email':'rider@example.test'}]
        with patch.object(quickrent, 'new_supabase', return_value=identity), patch.object(
                quickrent, 'SUPABASE_SERVICE_ROLE_KEY', 'server-test'), patch.object(quickrent, 'db', self.db):
            response = self.client.post('/customer/login', data={'form_token':token,
                'email':'rider@example.test', 'password':'test-only'})
            self.assertEqual(response.location, '/customer/dashboard')
            shop_preview = self.client.get('/shop/dashboard')
            self.assertIn('Shop Owner · Preview'.encode(), shop_preview.data)
            self.assertNotIn(b'BK-TEST', shop_preview.data)
            self.assertFalse(self.db.writes)
            with self.client.session_transaction() as sess:
                self.assertNotIn('shop_owner', sess)
                self.assertNotIn('user', sess)
                self.assertEqual(sess['customer']['id'], 'rider-id')

    def test_missing_profile_never_grants_owner_access_from_metadata(self):
        token = re.search(rb'name="form_token" value="([^"]+)"', self.client.get('/login').data)[1].decode()
        identity = MagicMock()
        identity.auth.sign_in_with_password.return_value = SimpleNamespace(
            user=SimpleNamespace(id='person', user_metadata={'quickrent_storefront':{}}),
            session=SimpleNamespace(access_token='test-jwt', expires_at=int(time.time()) + 300))
        with patch.object(quickrent, 'new_supabase', return_value=identity), patch.object(
                quickrent, 'SUPABASE_SERVICE_ROLE_KEY', 'server-test'), patch.object(quickrent, 'db', self.db):
            response = self.client.post('/login', data={'form_token':token,
                'email':'user@example.test', 'password':'test-only'})
            self.assertEqual(response.status_code, 403)
            self.assertFalse(self.db.writes)

    def test_maximum_price_uses_the_integer_api_contract(self):
        original = Query.lte
        def require_integer(query, key, ceiling):
            self.assertIs(type(ceiling), int)
            self.assertEqual(ceiling, 699)
            return original(query, key, ceiling)
        with patch.object(quickrent, 'public_database', return_value=self.db), patch.object(
            Query, 'lte', require_integer):
            page = self.client.get('/browse?max_rate=699.90')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Near City Scooter', page.data)
        self.assertNotIn(b'Far City Car', page.data)

    def test_unconfirmed_vehicle_and_shop_writes_dont_show_success(self):
        self.owner()
        original = Query.execute
        def decline_write(query):
            if query.action:
                return SimpleNamespace(data=[])
            return original(query)
        with patch.object(quickrent, 'user_database', return_value=self.db), patch.object(
            Query, 'execute', decline_write):
            vehicle = self.client.post('/shop/vehicles/near/edit', data={
                'workspace':'1', 'form_token':'valid-form-token', 'name':'Near City Scooter',
                'type':'scooter', 'daily_rate':'300', 'status':'available',
            })
            shop = self.client.post('/shop/settings', data={
                'workspace':'1', 'form_token':'valid-form-token', 'shop_name':'Local Garage',
                'city':'Pune', 'address':'Public Shop Street', 'latitude':'18.52', 'longitude':'73.85',
            })
        self.assertEqual(vehicle.status_code, 400)
        self.assertIn(b'could not confirm the vehicle was saved', vehicle.data)
        self.assertEqual(shop.status_code, 400)
        self.assertIn(b'could not confirm the storefront was saved', shop.data)
        with self.client.session_transaction() as sess:
            self.assertFalse(sess.get('_flashes'))

    def test_provider_timeouts_offer_listing_retry_without_a_fake_not_found(self):
        with patch.object(quickrent, 'public_database', side_effect=ReadTimeout('synthetic timeout')), self.assertLogs(
            quickrent.app.logger, 'ERROR'):
            for path, noun in (('/shops/local-garage', b'shop'), ('/vehicle/near', b'vehicle')):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 503)
                self.assertIn(b'This ' + noun + b' could not be loaded', page.data)
                self.assertIn(b'Try again', page.data)
                self.assertNotIn(b'synthetic timeout', page.data)

    def test_saved_page_separates_device_saves_and_keeps_unpublished_details_hidden(self):
        self.renter()
        public = self.db.data['vehicles'][0]
        hidden = self.db.data['vehicles'][1]
        self.db.data['wishlists'] = [
            {'id':'one','customer_id':'rider-id','vehicle_id':public['id'],'vehicles':public},
            {'id':'two','customer_id':'rider-id','vehicle_id':hidden['id'],'vehicles':hidden},
        ]
        with patch.object(quickrent, 'db', self.db), patch.object(quickrent, 'public_database', return_value=self.db):
            page = self.client.get('/customer/wishlist')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Saved on this device', page.data)
        self.assertIn(b'Saved to your account', page.data)
        self.assertIn(b'Near City Scooter', page.data)
        self.assertIn(b'Listing no longer available', page.data)
        self.assertNotIn(b'Other Fleet', page.data)

    def test_account_save_validation_and_listing_availability(self):
        self.renter()
        unavailable_db = MagicMock()
        with patch.object(quickrent, 'db', unavailable_db):
            self.assertEqual(self.client.post('/api/customer/wishlist/toggle', json={}).status_code, 400)
            unavailable_db.table.assert_not_called()
        with patch.object(quickrent, 'db', self.db), patch.object(quickrent, 'public_database', return_value=self.db):
            missing = self.client.post('/api/customer/wishlist/toggle', json={'vehicle_id':'not-listed'})
        self.assertEqual(missing.status_code, 404)
        self.assertFalse(self.db.writes)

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
        client.auth.sign_up.return_value.user = SimpleNamespace(id='new-owner', identities=[object()])
        with patch.object(quickrent, 'new_supabase', return_value=client), patch.object(
                quickrent, 'SUPABASE_SERVICE_ROLE_KEY', 'server-test'), patch.object(
                quickrent, 'provision_shop_owner') as provision:
            response = self.client.post('/shop/register',data=data)
            provision.assert_called_once_with('new-owner')
            provision.reset_mock()
            client.auth.sign_up.return_value.user = SimpleNamespace(id='hidden', identities=[])
            self.client.post('/shop/register', data=data)
            provision.assert_not_called()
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
        self.assertEqual(self.client.get('/dashboard').location,'/login')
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

    def test_owner_page_combines_shop_operations_without_leaking_other_shops(self):
        self.owner()
        self.db.data['bookings'].extend([
            dict(self.db.data['bookings'][0], id='paid-booking', booking_ref='BK-OWN-PAID',
                 status='completed', payment_status='paid', total_amount='125.50'),
            dict(self.db.data['bookings'][0], id='other-booking', booking_ref='BK-HIDDEN',
                 vehicle_id='out-of-scope', status='completed', payment_status='paid', total_amount=8888),
        ])
        self.db.data['verified_rental_reviews'].append(
            dict(self.db.data['verified_rental_reviews'][0],
                 shop_id='shop-b', vehicle_id='out-of-scope', comment='PRIVATE SHOP REVIEW'))
        with patch.object(quickrent, 'user_database', return_value=self.db):
            page = self.client.get('/shop/dashboard')
        self.assertEqual(page.status_code, 200)
        for fragment in ('overview', 'bookings', 'history', 'fleet', 'payments', 'reviews', 'storefront'):
            self.assertIn(f'href="#{fragment}"'.encode(), page.data)
            self.assertIn(f'id="{fragment}"'.encode(), page.data)
        for value in ('BK-OWN-PAID', '125.50', 'Clear pickup instructions.', 'Edit storefront'):
            self.assertIn(value.encode(), page.data)
        for value in ('BK-HIDDEN', '8,888', 'PRIVATE SHOP REVIEW', 'DO-NOT-SEND', 'rider-id'):
            self.assertNotIn(value.encode(), page.data)
        self.assertEqual(self.client.get('/dashboard').location, '/login')

    def test_owner_edit_stays_on_workspace_and_validation_does_not_write(self):
        self.owner()
        with patch.object(quickrent, 'user_database', return_value=self.db):
            edit_page = self.client.get('/shop/dashboard?edit=near')
            self.assertEqual(edit_page.status_code, 200)
            self.assertIn(b'Edit Near City Scooter', edit_page.data)
            self.assertEqual(self.client.get('/shop/dashboard?edit=out-of-scope').status_code, 404)
            response = self.client.post('/shop/vehicles/near/edit', data={
                'workspace':'1','form_token':'valid-form-token','name':'Near City Scooter',
                'type':'scooter','daily_rate':'-5','status':'available',
            })
            self.assertEqual(response.status_code, 400)
            self.assertIn(b'Check the information below.', response.data)
            self.assertIn(b'id="vehicle-editor"', response.data)
            self.assertFalse(self.db.writes)
            posted = self.client.post('/shop/vehicles/near/edit', data={
                'workspace':'1','form_token':'valid-form-token','name':'Near City Scooter',
                'type':'scooter','daily_rate':'300','status':'available',
            })
            self.assertEqual(posted.location, '/shop/dashboard#fleet')
            self.assertEqual(self.db.writes[0][2][0]['id'], 'near')

    def test_owner_preview_does_not_read_shop_data_and_writes_are_locked(self):
        for signed_in_rider in (False, True):
            if signed_in_rider:
                self.renter()
            with self.subTest(signed_in_rider=signed_in_rider), patch.object(
                    quickrent, 'user_database') as owner_db:
                preview = self.client.get('/shop/dashboard?edit=near')
                self.assertEqual(preview.status_code, 200)
                for text in (b'Your shop dashboard', b'Sign in to list a vehicle', b'Bookings', b'Payments', b'Reviews', b'Storefront'):
                    self.assertIn(text, preview.data)
                for text in (b'BK-TEST', b'Local Garage', b'customer_id', b'method="post"'):
                    self.assertNotIn(text, preview.data)
                self.assertEqual(preview.headers['Cache-Control'], 'no-store')
                self.assertEqual(self.client.get('/shop/vehicles/new').location, '/shop/sign-in')
                self.assertEqual(self.client.post('/shop/vehicles/new', data={'name':'Test'}).status_code, 401)
                self.assertEqual(self.client.post('/shop/bookings/booking-id/status', data={'action':'accept'}).status_code, 401)
                owner_db.assert_not_called()

    def test_guest_can_browse_categories_and_details_before_booking_sign_in(self):
        home = self.client.get('/customer/dashboard')
        self.assertIn(b'href="/browse" class="hero-action"', home.data)
        for kind in ('car', 'bike', 'scooter'):
            q = self.client.get(f'/customer/vehicles?type={kind}')
            self.assertEqual(q.location, f'/browse?type={kind}')
        self.assertEqual(self.client.get('/customer/vehicles?type=https://example.com').location, '/browse')
        with patch.object(quickrent, 'public_database', return_value=self.db):
            card = self.client.get('/browse?type=scooter')
            self.assertEqual(card.status_code, 200)
            self.assertIn(b'href="/vehicle/near" aria-label="View details', card.data)
            self.assertNotIn(b'Far City Car', card.data)
            listing = self.client.get('/vehicle/near')
            self.assertEqual(listing.status_code, 200)
            self.assertIn(b'Sign in to book', listing.data)
            self.assertIn(b'Clear pickup instructions.', listing.data)
        self.assertEqual(self.client.get('/customer/vehicles?vehicle_id=near').location, '/customer/login')
        with self.client.session_transaction() as sess:
            self.assertEqual(sess['rider_destination'], ['customer_vehicles', 'near'])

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

    def test_service_worker_can_control_root_and_protected_routes_are_not_cacheable(self):
        with self.client.get('/sw.js') as worker:
            self.assertEqual(worker.status_code,200)
            self.assertEqual(worker.headers['Service-Worker-Allowed'],'/')
            self.assertIn('no-cache',worker.headers['Cache-Control'])
        self.assertEqual(self.client.get('/customer/login').headers['Cache-Control'],'no-store')
        with self.client.get('/static/pwa/manifest.webmanifest') as manifest:
            self.assertEqual(manifest.status_code,200)

    def test_unenabled_marketplace_cannot_register_with_provider(self):
        with patch.dict(quickrent.app.config, {'MARKETPLACE_ENABLED':False}), patch.object(
            quickrent, 'new_supabase'
        ) as provider:
            home = self.client.get('/browse')
            self.assertEqual(home.status_code, 200)
            self.assertIn(b'not enabled here yet', home.data)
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
