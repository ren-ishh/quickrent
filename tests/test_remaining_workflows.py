import unittest
from unittest.mock import MagicMock, patch
import test_booking_journey as journey
from test_booking_journey import reservation
import app as quickrent


class RemainingWorkflows(unittest.TestCase):
    setUp = journey.BookingJourneyTest.setUp
    def test_receipts_only_include_own_paid_bookings_and_exact_prices(self):
        paid = reservation(status='active', payment='paid')
        unpaid = dict(reservation(status='active'), id='unpaid', booking_ref='BK-UNPAID')
        other = dict(paid, id='other', customer_id='other-rider', booking_ref='BK-OTHER')
        refund = dict(paid, id='refunded', payment_status='refunded', booking_ref='BK-REFUNDED')
        self.db.data['bookings'] = [paid, unpaid, other, refund]
        with patch.object(quickrent, 'db', self.db):
            page = self.client.get('/customer/invoices')
            receipt = self.client.get('/customer/invoice/reservation-a/pdf')
            for bid in ('unpaid', 'other', 'refunded'):
                self.assertEqual(self.client.get(f'/customer/invoice/{bid}/pdf').location,
                                 '/customer/invoices')
        self.assertIn(b'BK-A', page.data)
        self.assertIn(b'399.25', page.data)
        self.assertNotIn(b'BK-UNPAID', page.data)
        self.assertNotIn(b'BK-OTHER', page.data)
        self.assertNotIn(b'BK-REFUNDED', page.data)
        self.assertEqual(receipt.mimetype, 'application/pdf')
        self.assertIn(b'RENTAL RECEIPT', receipt.data)
        self.assertIn(b'399.25', receipt.data)
        self.assertEqual(self.db.writes, [])

    def test_dashboard_counts_paid_active_not_unpaid_completed_in_spend(self):
        self.db.data['bookings'] = [
            reservation(status='active', payment='paid'),
            dict(reservation(status='completed'), id='unpaid', total_amount=1000),
            dict(reservation(status='completed', payment='refunded'), id='refunded', total_amount=3000),
        ]
        with patch.object(quickrent, 'db', self.db):
            page = self.client.get('/customer/dashboard')
        self.assertIn(b'399.25', page.data)
        self.assertNotIn(b'1,000', page.data)
        self.assertEqual(quickrent.recorded_spend(self.db.data['bookings']), quickrent.Decimal('399.25'))

    def test_dashboard_outage_does_not_show_zero_totals(self):
        failure = MagicMock()
        failure.table.side_effect = RuntimeError('test outage')
        with patch.object(quickrent, 'db', failure), self.assertLogs(quickrent.app.logger, 'ERROR'):
            page = self.client.get('/customer/dashboard')
        self.assertIn(b'Booking totals are temporarily unavailable', page.data)
        self.assertNotIn(b'hstat-val">0</span>', page.data)

    def test_refunded_booking_cannot_open_checkout(self):
        self.db.data['bookings'] = [reservation(status='active', payment='refunded')]
        with patch.object(quickrent, 'db', self.db), patch.object(quickrent, 'razorpay_client') as gateway:
            response = self.client.post('/api/customer/payment/create', json={'booking_id':'reservation-a'})
            detail = self.client.get('/customer/booking/reservation-a')
        self.assertEqual(response.status_code, 409)
        self.assertNotIn(b'id="pay-booking"', detail.data)
        gateway.assert_not_called()

    def test_read_outages_have_retry_page_and_review_api_returns_json(self):
        failure = MagicMock()
        failure.table.side_effect = RuntimeError('test outage')
        with patch.object(quickrent, 'db', failure), self.assertLogs(quickrent.app.logger, 'ERROR'):
            for path in ('/customer/reviews','/customer/invoices','/customer/booking/reservation-a',
                         '/customer/invoice/reservation-a/pdf'):
                with self.subTest(path=path):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 503)
                    self.assertIn(b'temporarily unavailable', response.data)
                    self.assertIn(b'Try again', response.data)
                    self.assertEqual(response.headers['Cache-Control'], 'no-store')
            response = self.client.post('/api/customer/review/submit',
                                        json={'booking_id':'reservation-a','rating':5})
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.get_json()['success'])


if __name__ == '__main__':
    unittest.main()
