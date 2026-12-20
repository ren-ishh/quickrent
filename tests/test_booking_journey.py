import os
import time
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault('SUPABASE_URL', 'https://example.supabase.co')
os.environ.setdefault('SUPABASE_KEY', 'test-key-not-used')
os.environ.setdefault('FLASK_SECRET_KEY', 'test-only-quickrent-session-key-012345')

import app as quickrent
from test_marketplace import DemoDB


def reservation(status='pending', payment='pending', managed=True):
    return {
        'id':'reservation-a', 'customer_id':'rider-a', 'vehicle_id':'vehicle-a', 'booking_ref':'BK-A',
        'status':status, 'payment_status':payment, 'total_amount':399.25, 'start_date':'2026-12-30',
        'end_date':'2026-12-31',
        'vehicles':{'id':'vehicle-a','name':'Fixture Car','type':'car','shop_id':'shop-a' if managed else None},
    }


class BookingJourneyTest(unittest.TestCase):
    def setUp(self):
        quickrent.app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
        self.client = quickrent.app.test_client()
        self.db = DemoDB()
        with self.client.session_transaction() as sess:
            sess['customer'] = {'id':'rider-a','name':'Fixture Rider','email':'fixture@example.test'}
            sess['access_token'] = 'rider-fixture-jwt'
            sess['auth_expires'] = time.time() + 1000

    def test_checkout_requires_acceptance_and_charges_the_saved_total(self):
        gateway = MagicMock()
        gateway.order.create.return_value = {'id':'order_one'}
        with patch.object(quickrent, 'db', self.db), patch.object(
                quickrent, 'razorpay_client', return_value=(gateway,'key')):
            self.db.data['bookings'] = [reservation()]
            payload = {'booking_id':'reservation-a', 'amount':1}
            self.assertEqual(self.client.post('/api/customer/payment/create',json=payload).status_code,409)
            gateway.order.create.assert_not_called()
            self.db.data['bookings'] = [reservation('active')]
            response = self.client.post('/api/customer/payment/create',json=payload)
            self.assertEqual(response.json['amount'], 39925)
            self.assertEqual(gateway.order.create.call_args.args[0]['amount'], 39925)

    def test_checkout_records_only_captured_payment_matching_the_booking(self):
        gateway = MagicMock()
        self.db.data['bookings'] = [reservation('active')]
        gateway.order.fetch.return_value = dict(id='order_one', amount=39925, currency='INR',
            notes={'quickrent_customer':'rider-a','quickrent_booking':'reservation-a'})
        payment = dict(order_id='order_one',id='payment_one',status='captured',currency='INR',amount=1)
        gateway.payment.fetch.return_value = payment
        payload = dict(booking_id='reservation-a',razorpay_order_id='order_one',
                       razorpay_payment_id='payment_one',razorpay_signature='fixture')
        with patch.object(quickrent, 'db', self.db), patch.object(
                quickrent, 'razorpay_client', return_value=(gateway,'key')):
            self.assertEqual(self.client.post('/api/customer/payment/verify',json=payload).status_code,409)
            self.assertFalse(self.db.writes)
            payment['amount'] = 39925
            response = self.client.post('/api/customer/payment/verify',json=payload)
            self.assertTrue(response.json['success'])
            gateway.utility.verify_payment_signature.assert_called()
            self.assertEqual(self.db.writes[0][1][1]['amount'],399.25)
            self.assertEqual(self.db.writes[1][1][1]['payment_status'],'paid')

    def test_pending_marketplace_booking_explains_approval_and_has_no_checkout(self):
        self.db.data['bookings'] = [reservation()]
        with patch.object(quickrent, 'db', self.db):
            list_page = self.client.get('/customer/bookings?status=pending')
            detail = self.client.get('/customer/booking/reservation-a')
        self.assertEqual(list_page.status_code, 200)
        self.assertIn(b'Awaiting shop approval', list_page.data)
        self.assertIn(b'The shop needs to accept your request before you can pay.', list_page.data)
        self.assertNotIn(b'View and pay', list_page.data)
        self.assertIn(b'data-cancel-booking=', list_page.data)
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn(b'checkout.razorpay.com', detail.data)
        self.assertNotIn(b'id="pay-booking"', detail.data)

    def test_accepted_unpaid_marketplace_booking_has_payment_but_not_cancellation(self):
        self.db.data['bookings'] = [reservation(status='active')]
        with patch.object(quickrent, 'db', self.db):
            list_page = self.client.get('/customer/bookings')
            detail = self.client.get('/customer/booking/reservation-a')
        self.assertIn(b'View and pay', list_page.data)
        self.assertNotIn(b'data-cancel-booking=', list_page.data)
        self.assertIn(b'id="pay-booking"', detail.data)
        self.assertNotIn(b'checkout.razorpay.com', detail.data)

    def test_paid_legacy_booking_has_receipt_and_cannot_be_cancelled_here(self):
        self.db.data['bookings'] = [reservation(status='active', payment='paid', managed=False)]
        with patch.object(quickrent, 'db', self.db):
            page = self.client.get('/customer/bookings')
            response = self.client.post('/api/customer/bookings/reservation-a/cancel', json={})
        self.assertIn(b'Receipt', page.data)
        self.assertNotIn(b'data-cancel-booking=', page.data)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.db.writes, [])

    def test_cancellation_uses_authenticated_rpc_for_eligible_marketplace_request(self):
        self.db.data['bookings'] = [reservation()]
        gateway = MagicMock()
        gateway.rpc.return_value.execute.return_value.data = True
        with patch.object(quickrent, 'db', self.db), patch.object(quickrent, 'user_database', return_value=gateway):
            response = self.client.post('/api/customer/bookings/reservation-a/cancel', json={})
        self.assertEqual(response.status_code, 200)
        gateway.rpc.assert_called_once_with('cancel_marketplace_booking', {'booking_key':'reservation-a'})
        self.assertEqual(self.db.writes, [])

    def test_booking_filters_have_distinct_empty_and_unavailable_states(self):
        self.db.data['bookings'] = [reservation()]
        with patch.object(quickrent, 'db', self.db):
            empty = self.client.get('/customer/bookings?status=completed')
            fallback = self.client.get('/customer/bookings?status=not-supported')
        self.assertIn(b'No completed bookings', empty.data)
        self.assertIn(b'BK-A', fallback.data)
        failing = MagicMock()
        failing.table.side_effect = RuntimeError('test read outage')
        with patch.object(quickrent, 'db', failing), self.assertLogs(quickrent.app.logger, 'ERROR'):
            unavailable = self.client.get('/customer/bookings?status=pending')
        self.assertEqual(unavailable.status_code, 503)
        self.assertIn(b'Could not load bookings', unavailable.data)
        self.assertNotIn(b'No bookings yet', unavailable.data)


if __name__ == '__main__':
    unittest.main()
