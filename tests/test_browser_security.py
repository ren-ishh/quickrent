import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault('SUPABASE_URL', 'https://example.supabase.co')
os.environ.setdefault('SUPABASE_KEY', 'test-key-not-used')
os.environ.setdefault('FLASK_SECRET_KEY', 'test-only-quickrent-session-key-012345')
import app as quickrent


class BrowserSecurityTests(unittest.TestCase):
    def setUp(self):
        self.client = quickrent.app.test_client()
        with self.client.session_transaction() as data:
            data['customer'] = {'id': 'fixture-rider', 'name': 'Fixture'}
            data['auth_expires'] = int(time.time()) + 300

    def test_browser_write_requires_same_origin_when_origin_metadata_is_present(self):
        for headers in (
            {'Sec-Fetch-Site': 'cross-site'},
            {'Sec-Fetch-Site': 'same-site'},
            {'Origin': 'https://other.example'},
            {'Referer': 'https://other.example/page'},
        ):
            with self.subTest(headers=headers), patch.object(quickrent, 'db', Mock()) as db:
                response = self.client.post('/api/customer/profile/update', json={'name': 'Fixture'}, headers=headers)
                self.assertEqual(response.status_code, 403)
                self.assertFalse(response.json['success'])
                db.table.assert_not_called()

    def test_valid_profile_update_is_scoped_to_signed_in_customer(self):
        with patch.object(quickrent, 'db', Mock()) as db:
            update = db.table.return_value.update
            update.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[{'id': 'fixture-rider'}])
            response = self.client.post('/api/customer/profile/update', json={'name': ' New name ', 'id': 'unrelated'},
                                        headers={'Sec-Fetch-Site':'same-origin', 'Origin':'http://localhost'})
            self.assertEqual(response.status_code, 200)
            update.assert_called_once_with({'name': 'New name', 'phone': '', 'city': ''})
            update.return_value.eq.assert_called_once_with('id', 'fixture-rider')

    def test_provider_failure_is_private_and_does_not_change_session_name(self):
        with patch.object(quickrent, 'db', Mock()) as db, self.assertLogs(quickrent.app.logger, 'WARNING'):
            db.table.side_effect = RuntimeError('fixture private error detail')
            response = self.client.post('/api/customer/profile/update', json={'name': 'New name'})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(b'fixture private error detail', response.data)
        with self.client.session_transaction() as data:
            self.assertEqual(data['customer']['name'], 'Fixture')

    def test_headers_and_active_icons(self):
        response = self.client.get('/customer/explore')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['X-Frame-Options'], 'DENY')
        self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
        self.assertIn("frame-ancestors 'none'", response.headers['Content-Security-Policy'])
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertEqual(response.data.count(b'aria-current="page"'), 1)
        self.assertIn(b'focusable="false"', response.data)

    def test_managed_booking_cannot_verify_payment_before_approval(self):
        booking = dict(id='fixture-booking', total_amount=200, customer_id='fixture-rider',
                       status='pending', payment_status='pending', vehicles={'shop_id':'fixture-shop'})
        provider = Mock()
        with patch.object(quickrent, 'owned_payment_booking', return_value=booking), patch.object(
            quickrent, 'razorpay_client', provider
        ), patch.object(quickrent, 'db', Mock()) as db:
            response = self.client.post('/api/customer/payment/verify', json={
                'booking_id': 'fixture-booking', 'razorpay_order_id': 'fixture-order',
                'razorpay_payment_id': 'fixture-payment', 'razorpay_signature': 'fixture-only',
            })
            self.assertEqual(response.status_code, 409)
            provider.assert_not_called()
            db.table.assert_not_called()
