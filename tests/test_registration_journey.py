import re
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from supabase_auth.errors import AuthApiError

from test_marketplace import DemoDB, Query, quickrent


class RegistrationQuery(Query):
    def execute(self):
        if self.action and self.action[0] == 'insert':
            if self.table == self.db.reject_write:
                return SimpleNamespace(data=[])
            row = {'id': str(uuid4()), **self.action[1]}
            self.db.data.setdefault(self.table, []).append(row)
            self.db.writes.append((self.table, dict(row)))
            return SimpleNamespace(data=[row])
        return super().execute()


class RegistrationDB(DemoDB):
    def __init__(self):
        super().__init__()
        self.reject_write = None

    def table(self, table):
        return RegistrationQuery(self, table)


class FakeAuth:
    def __init__(self):
        self.accounts = {}
        self.confirmed = set()
        self.error = None
        self.calls = 0

    def sign_up(self, payload):
        self.calls += 1
        if self.error:
            raise self.error
        email = payload['email']
        if email in self.accounts:
            return SimpleNamespace(user=SimpleNamespace(id=str(uuid4()), identities=[]), session=None)
        row = SimpleNamespace(id=str(uuid4()), identities=[object()],
                              user_metadata=payload.get('options', {}).get('data', {}))
        self.accounts[email] = (row, payload['password'])
        return SimpleNamespace(user=row, session=None)

    def sign_in_with_password(self, payload):
        user, password = self.accounts[payload['email']]
        if password != payload['password']:
            raise AuthApiError('bad login', 400, 'invalid_credentials')
        if payload['email'] not in self.confirmed:
            raise AuthApiError('email pending', 400, 'email_not_confirmed')
        return SimpleNamespace(user=user, session=SimpleNamespace(access_token='mock-test-token',
                               expires_at=int(time.time()) + 300))


class RegistrationJourneys(unittest.TestCase):
    def setUp(self):
        self.client = quickrent.app.test_client()
        self.db = RegistrationDB()
        self.auth = FakeAuth()
        self.provider = SimpleNamespace(auth=self.auth, table=self.db.table)
        for p in [
            patch.dict(quickrent.app.config, {'TESTING':True,'SESSION_COOKIE_SECURE':False,'MARKETPLACE_ENABLED':True}),
            patch.object(quickrent, 'SUPABASE_SERVICE_ROLE_KEY', 'local-test-only'),
            patch.object(quickrent, 'new_supabase', return_value=self.provider),
            patch.object(quickrent, 'db', self.db),
            patch.object(quickrent, 'user_database', return_value=self.provider),
        ]:
            p.start()
            self.addCleanup(p.stop)

    def token(self, path):
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200)
        return re.search(rb'name="form_token" value="([^"]+)"', page.data)[1].decode()

    def submit(self, path, email='signup@example.test', **overrides):
        data = dict(form_token=self.token(path), name='Sample Person', email=email,
                    password='sample-password', confirm='sample-password', city='Pune',
                    shop_name='Demo storefront', address='Demo road', latitude='18.5', longitude='73.8')
        data.update(overrides)
        return self.client.post(path, data=data, follow_redirects=True)

    def login(self, path, email):
        return self.client.post(path, data=dict(form_token=self.token(path), email=email,
                                               password='sample-password'))

    def test_rider_signup_confirm_sign_in_and_enter_customer_dashboard(self):
        email = 'rider@example.test'
        page = self.submit('/customer/register', email=email)
        self.assertIn(b'Check your email', page.data)
        rows = self.db.data['profiles']
        self.assertEqual(rows[0]['role'], 'customer')
        self.assertEqual(self.db.data['customers'][0]['id'], rows[0]['customer_id'])
        self.assertEqual(self.login('/customer/login', email).status_code, 403)
        self.auth.confirmed.add(email)
        self.assertEqual(self.login('/customer/login', email).location, '/customer/dashboard')
        page = self.client.get('/customer/dashboard')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Sample', page.data)

    def test_shop_signup_confirm_sign_in_and_create_private_storefront(self):
        email = 'owner@example.test'
        page = self.submit('/shop/register', email=email)
        self.assertIn(b'check your inbox', page.data)
        self.assertEqual(self.db.data['profiles'][0]['role'], 'owner')
        self.assertFalse(any(row['name']=='Demo storefront' for row in self.db.data['shop_profiles']))
        self.assertEqual(self.login('/login', email).status_code, 403)
        self.auth.confirmed.add(email)
        self.assertEqual(self.login('/login', email).location, '/shop/dashboard')
        workspace = self.client.get('/shop/dashboard')
        self.assertEqual(workspace.status_code, 200)
        self.assertIn(b'Demo storefront', workspace.data)
        shop = next(row for row in self.db.data['shop_profiles'] if row['name']=='Demo storefront')
        self.assertIs(shop['is_published'], False)
        self.assertEqual(self.client.get('/dashboard').location, '/login')

    def test_duplicate_provider_responses_do_not_create_another_profile(self):
        for path in ('/customer/register','/shop/register'):
            with self.subTest(path=path):
                self.auth.error = AuthApiError('User already registered', 400, 'user_already_exists')
                response = self.submit(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'If this email is eligible', response.data)
                self.assertNotIn(b'User already registered', response.data)
        self.assertFalse(self.db.writes)

    def test_signup_rate_limit_is_actionable_for_both_roles(self):
        self.auth.error = AuthApiError('provider detail', 429, 'over_email_send_rate_limit')
        for path in ('/customer/register','/shop/register'):
            with self.subTest(path=path):
                response = self.submit(path)
                self.assertEqual(response.status_code, 429)
                self.assertIn(b'Wait a little before trying again', response.data)
                self.assertNotIn(b'sample-password', response.data)
                self.assertNotIn(b'provider detail', response.data)

    def test_no_provider_calls_when_shop_registration_is_not_ready(self):
        with patch.object(quickrent, 'SUPABASE_SERVICE_ROLE_KEY', None):
            response = self.submit('/shop/register')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.auth.calls, 0)

    def test_invalid_customer_email_does_not_contact_provider(self):
        response = self.submit('/customer/register',email='not-an-email')
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'Enter a valid email address.',response.data)
        self.assertEqual(self.auth.calls, 0)

    def test_unconfirmed_profile_write_has_no_false_success(self):
        self.db.reject_write = 'profiles'
        for path, email in (('/customer/register','rider@example.test'),('/shop/register','owner@example.test')):
            with self.subTest(path=path), self.assertLogs(quickrent.app.logger,'ERROR'):
                response = self.submit(path, email=email)
                self.assertEqual(response.status_code, 503)
                self.assertIn(b'Registration could not be confirmed',response.data)
                self.assertNotIn(b'sample-password',response.data)
        self.assertFalse(self.db.data.get('profiles', []))
