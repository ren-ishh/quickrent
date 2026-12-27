import re
import unittest
from unittest.mock import patch

import test_booking_journey as journey

qr = journey.quickrent
DETAIL = '/customer/booking/reservation-a'
CALENDAR = DETAIL + '/dates.ics'


class RiderCalendarTests(unittest.TestCase):
    setUp = journey.BookingJourneyTest.setUp

    def load(self, **fields):
        booking = journey.reservation(status='active')
        self.db.data['bookings'] = [dict(booking, **fields)]

    def test_download_has_two_private_local_dates_stable_ids_and_no_customer_data(self):
        self.load(pickup_location='Private home address', start_date='2026-12-31', end_date='2027-01-01')
        with patch.object(qr, 'db', self.db):
            response = self.client.get(CALENDAR)
            second = self.client.get(CALENDAR)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'text/calendar')
        self.assertIn('attachment;', response.headers['Content-Disposition'])
        self.assertEqual(response.cache_control.no_store, True)
        self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
        body = response.data
        self.assertTrue(body.endswith(b'END:VCALENDAR\r\n'))
        self.assertNotIn(b'\n', body.replace(b'\r\n', b''))
        lines = body.split(b'\r\n')
        self.assertTrue(all(len(line) <= 75 for line in lines))
        self.assertCountEqual([x for x in lines if x.startswith(b'DTSTART;')],
                              [b'DTSTART;VALUE=DATE:20261231', b'DTSTART;VALUE=DATE:20270101'])
        for line in [b'BEGIN:VEVENT', b'END:VEVENT', b'CLASS:PRIVATE', b'TRANSP:TRANSPARENT']:
            self.assertEqual(lines.count(line), 2)
        uids = re.findall(rb'UID:([^\r]+)', body)
        self.assertEqual(len(set(uids)), 2)
        self.assertEqual(uids, re.findall(rb'UID:([^\r]+)', second.data))
        for private in (b'Private home', b'fixture@example', b'Fixture Car', b'BK-A', b'399.25', b'rider-a', b'reservation-a'):
            self.assertNotIn(private, body)
        self.assertFalse(self.db.writes)

    def test_calendar_link_is_in_confirmed_booking_only(self):
        for status in ['active', 'pending', 'cancelled', 'completed', 'overdue', 'unknown']:
            with self.subTest(status=status), patch.object(qr, 'db', self.db):
                self.load(status=status)
                page = self.client.get(DETAIL)
                self.assertEqual(page.status_code, 200)
                self.assertEqual(CALENDAR.encode() in page.data, status == 'active')
                response = self.client.get(CALENDAR, follow_redirects=True)
                if status != 'active':
                    self.assertEqual(response.mimetype, 'text/html')
                    self.assertIn(b'Calendar download unavailable for this booking', response.data)
        self.assertFalse(self.db.writes)

    def test_owner_scope_and_login_restore_booking_not_automatic_download(self):
        self.load(customer_id='other-rider')
        with patch.object(qr, 'db', self.db):
            response = self.client.get(CALENDAR)
            self.assertEqual(response.location, '/customer/bookings')
            with self.client.session_transaction() as session:
                session.clear()
            response = self.client.get(CALENDAR)
            self.assertEqual(response.location, '/customer/login')
            with self.client.session_transaction() as session:
                self.assertEqual(session['rider_destination'], ['customer_booking_detail', 'reservation-a'])
        self.assertNotIn(b'BEGIN:VCALENDAR', response.data)

    def test_invalid_dates_do_not_generate_misleading_calendar(self):
        for value in (None, 'not-a-date', '2024-01-01'):
            with self.subTest(value=value), patch.object(qr, 'db', self.db):
                self.load(end_date=value)
                page = self.client.get(CALENDAR, follow_redirects=True)
                self.assertNotIn(CALENDAR.encode(), page.data)
                self.assertIn(b'missing or inconsistent', page.data)

    def test_detail_loads_once_and_never_invents_directions_or_distance(self):
        self.load(pickup_location='Station', status='cancelled', payment_status='paid')
        with patch.object(qr, 'db', self.db), patch.object(self.db, 'table', wraps=self.db.table) as calls:
            page = self.client.get(DETAIL)
        calls.assert_called_once_with('bookings')
        self.assertEqual(page.status_code, 200)
        for label in (b'Cancelled', b'Payment complete', b'Wed, 30 Dec 2026', b'Pickup:', b'Station'):
            self.assertIn(label, page.data)
        self.assertNotIn(b'Open directions', page.data)
        self.assertNotIn(b'km estimated route', page.data)

    def test_same_day_rentals_keep_both_events_and_outage_offers_retry(self):
        self.load(end_date='2026-12-30')
        with patch.object(qr, 'db', self.db):
            response = self.client.get(CALENDAR)
            self.assertEqual(response.data.count(b'DTSTART;VALUE=DATE:20261230'), 2)
            with patch.object(self.db, 'table', side_effect=RuntimeError('offline')), self.assertLogs(qr.app.logger, 'ERROR'):
                result = self.client.get(CALENDAR)
        self.assertEqual(result.status_code, 503)
        self.assertIn(b'Try again', result.data)
        self.assertNotIn(b'BEGIN:VCALENDAR', result.data)
