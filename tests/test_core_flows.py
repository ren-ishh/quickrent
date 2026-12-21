import os
import re
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault('SUPABASE_URL', 'https://example.supabase.co')
os.environ.setdefault('SUPABASE_KEY', 'test-key-not-used')
os.environ.setdefault('FLASK_SECRET_KEY', 'test-only-quickrent-session-key-012345')

from supabase_auth.errors import AuthApiError

import app as quickrent


def result(*rows):
    return SimpleNamespace(data=list(rows))


class QuickRentFlows(unittest.TestCase):
    def setUp(self):
        quickrent.app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        self.client = quickrent.app.test_client()

    def login_form(self, path='/customer/login'):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return re.search(r'name="form_token" value="([^"]+)"', response.get_data(as_text=True))[1]

    def sign_in(self, role, path, expected):
        provider = MagicMock()
        provider.auth.sign_in_with_password.return_value = SimpleNamespace(
            user=SimpleNamespace(id='user-id'),
            session=SimpleNamespace(access_token='test-token', expires_at=int(time.time()) + 600),
        )
        provider.table.return_value.select.return_value.eq.return_value.execute.side_effect = [
            result({'role': role, 'customer_id': 'renter-id'}),
            result({'name': 'Test renter', 'email': 'test@example.test'}),
        ]
        token = self.login_form(path)
        with patch.object(quickrent, 'SUPABASE_SERVICE_ROLE_KEY', None), patch.object(quickrent, 'new_supabase', return_value=provider):
            response = self.client.post(path, data={
                'email': ' test@example.test ', 'password': '  tested password  ', 'form_token': token,
            })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, expected)
        provider.auth.sign_in_with_password.assert_called_once_with({
            'email': 'test@example.test', 'password': '  tested password  ',
        })
        return response

    def set_customer(self, expired=False):
        with self.client.session_transaction() as sess:
            sess['customer'] = {'id': 'renter-id', 'name': 'Test renter', 'email': 'test@example.test'}
            sess['auth_expires'] = int(time.time()) + (-1 if expired else 600)

    def test_customer_routes_to_customer_dashboard_and_logout(self):
        self.sign_in('customer', '/customer/login', '/customer/dashboard')
        with self.client.session_transaction() as sess:
            self.assertEqual(sess['customer']['id'], 'renter-id')
            self.assertNotIn('user', sess)
        self.assertEqual(self.client.get('/customer/logout').location, '/customer/login')
        self.assertEqual(self.client.get('/customer/bookings').location, '/customer/login')

    def test_staff_routes_to_staff_dashboard(self):
        self.sign_in('admin', '/login', '/dashboard')
        with self.client.session_transaction() as sess:
            self.assertIn('user', sess)
            self.assertNotIn('customer', sess)

    def test_login_rejects_missing_form_token_without_calling_provider(self):
        with patch.object(quickrent, 'new_supabase') as provider:
            r = self.client.post('/login', data={'email': 'test@example.test', 'password': 'example'})
        self.assertEqual(r.status_code, 400)
        provider.assert_not_called()

    def test_login_handles_credentials_and_email_confirmation_distinctly(self):
        for code, expected, message, provider_status in [
            ('invalid_credentials', 401, b'Email or password is incorrect.', 400),
            ('email_not_confirmed', 403, b'Confirm your email before signing in.', 400),
            ('over_request_rate_limit', 429, b'Too many sign-in attempts.', 429),
        ]:
            with self.subTest(code=code), patch.object(quickrent, 'new_supabase') as provider:
                token = self.login_form()
                provider.return_value.auth.sign_in_with_password.side_effect = AuthApiError('provider detail', provider_status, code)
                r = self.client.post('/customer/login', data={
                    'email': 'test@example.test', 'password': 'not-repeated-back', 'form_token': token,
                })
                self.assertEqual(r.status_code, expected)
                self.assertIn(message, r.data)
                self.assertIn(b'value="test@example.test"', r.data)
                self.assertNotIn(b'not-repeated-back', r.data)
                self.assertNotIn(b'provider detail', r.data)

    def test_registration_requires_the_form_token_without_contacting_provider(self):
        with patch.object(quickrent, 'new_supabase') as provider:
            response = self.client.post('/customer/register', data={
                'email': 'rider@example.test', 'password': 'do-not-return', 'confirm': 'do-not-return',
            })
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'rider@example.test', response.data)
        self.assertNotIn(b'do-not-return', response.data)
        provider.assert_not_called()

    def test_registration_keeps_details_but_not_password_on_validation_error(self):
        form = self.client.get('/customer/register').get_data(as_text=True)
        token = re.search(r'name="form_token" value="([^"]+)"', form)[1]
        with patch.object(quickrent, 'SUPABASE_SERVICE_ROLE_KEY', 'fake-service-key'), patch.object(
            quickrent, 'new_supabase'
        ) as provider:
            response = self.client.post('/customer/register', data={
                'form_token':token, 'name':'Test Rider', 'email':'rider@example.test',
                'city':'Pune', 'password':'do-not-return', 'confirm':'not-the-same',
            })
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'Passwords do not match.', response.data)
        self.assertIn(b'value="Pune"', response.data)
        self.assertNotIn(b'do-not-return', response.data)
        self.assertNotIn(b'not-the-same', response.data)
        provider.assert_not_called()

    def test_provider_outage_can_be_retried_without_losing_form(self):
        token = self.login_form()
        with patch.object(quickrent, 'new_supabase', side_effect=RuntimeError('test outage')), self.assertLogs(quickrent.app.logger, 'ERROR'):
            r = self.client.post('/customer/login', data={
                'email': 'test@example.test', 'password': 'not-repeated-back', 'form_token': token,
            })
        self.assertEqual(r.status_code, 503)
        self.assertIn(b'Sign-in is temporarily unavailable', r.data)
        self.assertIn(token.encode(), r.data)

    def test_expired_customer_api_returns_json_not_a_login_page(self):
        self.set_customer(expired=True)
        r = self.client.get('/api/customer/nearby-shops')
        self.assertEqual(r.status_code, 401)
        self.assertFalse(r.get_json()['success'])

    def test_expired_rider_resumes_booking_details_after_signing_in(self):
        self.set_customer(expired=True)
        self.assertEqual(self.client.get('/customer/booking/rental-14?next=/dashboard').location,
                         '/customer/login')
        self.assertIn(b'Your session ended.', self.client.get('/customer/login').data)
        self.sign_in('customer', '/customer/login', '/customer/booking/rental-14')
        with self.client.session_transaction() as sess:
            self.assertNotIn('rider_destination', sess)
            self.assertNotIn('login_expired_notice', sess)

    def test_rider_resumes_the_booking_list_or_selected_vehicle(self):
        for requested, expected in (
            ('/customer/bookings?next=/dashboard', '/customer/bookings'),
            ('/customer/vehicles?vehicle_id=car-5', '/customer/vehicles?vehicle_id=car-5'),
        ):
            with self.subTest(requested=requested):
                self.assertEqual(self.client.get(requested).location, '/customer/login')
                self.sign_in('customer', '/customer/login', expected)
                self.client.get('/customer/logout')

    def test_staff_sign_in_discards_rider_destination(self):
        self.assertEqual(self.client.get('/customer/booking/rental-14').location, '/customer/login')
        self.sign_in('admin', '/customer/login', '/dashboard')
        with self.client.session_transaction() as sess:
            self.assertNotIn('rider_destination', sess)
            self.assertNotIn('customer', sess)

    def test_expired_api_request_does_not_save_a_resume_action(self):
        self.set_customer(expired=True)
        r = self.client.post('/api/customer/bookings/rental-14/cancel', json={})
        self.assertEqual(r.status_code, 401)
        with self.client.session_transaction() as sess:
            self.assertNotIn('rider_destination', sess)
        self.sign_in('customer', '/customer/login', '/customer/dashboard')

    def test_catalog_distinguishes_missing_optional_categories(self):
        self.set_customer()
        with patch.object(quickrent, 'db', MagicMock()) as db:
            db.table.return_value.select.return_value.order.return_value.eq.return_value.execute.return_value = result(
                {'id': 'v1', 'name': 'Test car', 'type': 'car', 'daily_rate': 500, 'status': 'available'},
            )
            r = self.client.get('/customer/vehicles?tier=premium')
        self.assertEqual(r.status_code, 200)
        self.assertIn(b'does not have category data yet', r.data)

    def test_catalog_reports_data_outage_instead_of_returning_empty_inventory(self):
        self.set_customer()
        with patch.object(quickrent, 'db', MagicMock()) as db, self.assertLogs(quickrent.app.logger, 'ERROR'):
            db.table.side_effect = RuntimeError('test outage')
            r = self.client.get('/customer/vehicles?status=available')
        self.assertEqual(r.status_code, 503)
        self.assertIn(b'The vehicle catalog is temporarily unavailable.', r.data)

    def payment_booking(self):
        return {'id': 'booking-id', 'customer_id': 'renter-id', 'status': 'pending',
                'payment_status': 'pending', 'total_amount': '499.95'}

    def test_checkout_order_uses_saved_amount(self):
        self.set_customer()
        provider = MagicMock()
        provider.order.create.return_value = {'id': 'order-test'}
        with patch.object(quickrent, 'owned_payment_booking', return_value=self.payment_booking()), patch.object(
            quickrent, 'razorpay_client', return_value=(provider, 'public-test-key')
        ):
            r = self.client.post('/api/customer/payment/create', json={'booking_id': 'booking-id'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['amount'], 49995)
        self.assertEqual(provider.order.create.call_args.args[0]['amount'], 49995)

    def test_checkout_missing_booking_does_not_contact_gateway(self):
        self.set_customer()
        with patch.object(quickrent, 'owned_payment_booking', return_value=None), patch.object(quickrent, 'razorpay_client') as payment:
            r = self.client.post('/api/customer/payment/create', json={'booking_id': 'missing-booking'})
        self.assertEqual(r.status_code, 404)
        payment.assert_not_called()

    def test_checkout_records_confirmed_provider_amount_and_reuses_the_record(self):
        self.set_customer()
        provider = MagicMock()
        provider.order.fetch.return_value = {'id': 'order-test', 'currency': 'INR', 'amount': 49995,
            'notes': {'quickrent_booking': 'booking-id', 'quickrent_customer': 'renter-id'}}
        provider.payment.fetch.return_value = {'id': 'pay-test', 'order_id': 'order-test',
            'status': 'captured', 'currency': 'INR', 'amount': 49995}
        form = {'booking_id': 'booking-id', 'razorpay_order_id': 'order-test',
                'razorpay_payment_id': 'pay-test', 'razorpay_signature': 'accepted-by-test-double'}
        with patch.object(quickrent, 'owned_payment_booking', return_value=self.payment_booking()), patch.object(
            quickrent, 'razorpay_client', return_value=(provider, 'public-test-key')
        ), patch.object(quickrent, 'db', MagicMock()) as db:
            table = db.table.return_value
            table.select.return_value.eq.return_value.eq.return_value.eq.return_value.execute.side_effect = [
                result(), result({'id': 'payment-row'}),
            ]
            for _ in range(2):
                r = self.client.post('/api/customer/payment/verify', json=form)
                self.assertEqual(r.status_code, 200)
            table.insert.assert_called_once()
            self.assertEqual(table.insert.call_args.args[0]['amount'], 499.95)

    def test_request_scoped_database_does_not_share_customer_token(self):
        self.set_customer()
        with self.client.session_transaction() as sess:
            sess['access_token'] = 'session-only-token'
        alice, anonymous = MagicMock(), MagicMock()
        alice.table.return_value.select.return_value.order.return_value.execute.return_value = result()
        anonymous.table.return_value.select.return_value.order.return_value.execute.return_value = result()
        with patch.object(quickrent, 'SUPABASE_SERVICE_ROLE_KEY', None), patch.object(
            quickrent, 'new_supabase', side_effect=[alice, anonymous]
        ):
            self.assertEqual(self.client.get('/customer/vehicles').status_code, 200)
            with quickrent.app.test_request_context('/'):
                self.assertIs(quickrent.request_database(), anonymous)
        alice.postgrest.auth.assert_called_once_with('session-only-token')
        anonymous.postgrest.auth.assert_not_called()

    def test_checkout_waits_for_captured_payment_before_writing(self):
        self.set_customer()
        provider = MagicMock()
        provider.order.fetch.return_value = {'id': 'order-test', 'currency': 'INR', 'amount': 49995,
            'notes': {'quickrent_booking': 'booking-id', 'quickrent_customer': 'renter-id'}}
        provider.payment.fetch.return_value = {'id': 'pay-test', 'order_id': 'order-test',
            'status': 'authorized', 'currency': 'INR', 'amount': 49995}
        with patch.object(quickrent, 'owned_payment_booking', return_value=self.payment_booking()), patch.object(
            quickrent, 'razorpay_client', return_value=(provider, 'public-test-key')
        ), patch.object(quickrent, 'db', MagicMock()) as db:
            r = self.client.post('/api/customer/payment/verify', json={
                'booking_id': 'booking-id', 'razorpay_order_id': 'order-test',
                'razorpay_payment_id': 'pay-test', 'razorpay_signature': 'accepted-by-test-double',
            })
        self.assertEqual(r.status_code, 409)
        db.table.assert_not_called()

    def test_review_uses_vehicle_from_completed_booking(self):
        self.set_customer()
        with self.client.session_transaction() as sess:
            sess['access_token'] = 'test-rider-token'
        with patch.object(quickrent, 'db', MagicMock()) as db, patch.object(quickrent, 'user_database') as user_db:
            bookings, reviews = MagicMock(), MagicMock()
            db.table.side_effect = {'bookings': bookings, 'reviews': reviews}.__getitem__
            bookings.select.return_value.eq.return_value.eq.return_value.eq.return_value.execute.return_value = result(
                {'vehicle_id': 'rented-vehicle'}
            )
            reviews.select.return_value.eq.return_value.eq.return_value.execute.return_value = result()
            r = self.client.post('/api/customer/review/submit', json={'booking_id': 'booking-id', 'rating': 5})
        self.assertEqual(r.status_code, 200)
        user_db.return_value.table.return_value.insert.assert_called_once()
        self.assertEqual(user_db.return_value.table.return_value.insert.call_args.args[0]['vehicle_id'], 'rented-vehicle')
        self.assertIsNone(user_db.return_value.table.return_value.insert.call_args.args[0]['comment'])
        reviews.insert.assert_not_called()


if __name__ == '__main__':
    unittest.main()
