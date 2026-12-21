import os
import unittest
from unittest.mock import Mock, patch

from flask import Flask
import local_shops as shops


class LocalShopsTest(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': ''})
        settings.start()
        self.addCleanup(settings.stop)
        self.app = Flask(__name__)
        self.app.add_url_rule('/api/customer/nearby-shops', view_func=shops.search, methods=['GET', 'POST'])
        self.client = self.app.test_client()
        shops.mapped_shops.cache_clear()
        self.addCleanup(shops.mapped_shops.cache_clear)

    def get(self, **params):
        return self.client.get('/api/customer/nearby-shops', query_string=params)

    def test_law_gate_queries_stay_in_punjab_and_keep_imprecise_addresses_unpinned(self):
        with patch.object(shops, 'nearby', return_value=[]), patch.object(shops, '_get') as geocoder:
            for name in ['Lawgate', 'Lawgate interior places', 'Law Gate LPU', 'car rentals near Law Gate']:
                data = self.get(area=name).json
                self.assertIn('Phagwara', data['label'])
                self.assertAlmostEqual(data['center']['lat'], 31.2524, places=4)
                local = next(s for s in data['items'] if 'Law Gate' in s['address'])
                self.assertNotIn('lat', local)
                self.assertNotIn('lng', local)
                self.assertNotIn('url', local)
                self.assertIsNone(local['distance_km'])
                self.assertTrue(local['phone'].startswith('+91'))
            geocoder.assert_not_called()
            hints = self.get(area='Lawgate', suggest='1').json
            self.assertIn('Phagwara', hints['items'][0]['label'])

    def test_nearby_places_take_priority_over_regional_fallback(self):
        shop = dict(name='Nearby', lat=31.2528, lng=75.6957, source='google')
        with patch.object(shops, 'nearby', return_value=[shop]):
            result = self.get(area='Lawgate interior places').json
            self.assertEqual([item['name'] for item in result['items']], ['Nearby'])
            self.assertLess(result['items'][0]['distance_km'], 0.1)

    def test_geo_coordinates_and_manual_near_me(self):
        with patch.object(shops, 'nearby', return_value=[]), patch.object(shops, 'resolve_area') as geocoder:
            prompt = self.get(area='bike rentals near me')
            self.assertTrue(prompt.json['needs_location'])
            self.assertEqual(prompt.json['kind'], 'bike')
            response = self.client.post(
                '/api/customer/nearby-shops', data={'lat': '31.252456', 'lng': '75.695747'}
            )
            self.assertEqual(response.status_code, 200)
            distances = [s['distance_km'] for s in response.json['items'] if s['distance_km'] is not None]
            self.assertTrue(distances)
            self.assertEqual(distances, sorted(distances))
            self.assertTrue(all(d <= 20 for d in distances))
            geocoder.assert_not_called()

    def test_neighborhood_outranks_unrelated_business(self):
        def feature(name, city, tag, country):
            return dict(
                properties=dict(name=name, city=city, osm_key=tag, countrycode=country),
                geometry={'coordinates': [75, 31]},
            )

        self.assertEqual(shops.parse_query('Car rentals Bangalore')[0], 'Bengaluru')
        shop_name, _, _ = shops.parse_query('Royal Drives Car Rental')
        self.assertIn('Law Gate', shops.alias_for(shop_name)[0])
        area, kind, gps = shops.parse_query('bike rentals in Koramangala')
        self.assertEqual((area, kind, gps), ('Koramangala', 'bike', False))
        best = shops.rank_areas(
            area,
            [
                feature('Bike Rentals in Goa', 'Candolim', 'amenity', 'in'),
                feature('Koramangala', 'Bengaluru', 'place', 'in'),
            ],
        )
        self.assertEqual(best[0][0], 'Koramangala, Bengaluru')
        best = shops.rank_areas(
            'Lawgate',
            [
                feature('Roosevelt Law Center', 'Seattle', 'office', 'us'),
                feature('Law gate', 'Phagwara', 'landuse', 'in'),
            ],
        )
        self.assertEqual(best[0][0], 'Law gate, Phagwara')

    def test_google_first_rich_fields_no_fake_values_or_unsafe_contacts(self):
        place = {
            'displayName': {'text': 'City Motorbike Rentals'},
            'location': {'latitude': 10, 'longitude': 20},
            'rating': 4.6,
            'userRatingCount': 29,
            'currentOpeningHours': {'openNow': False},
            'internationalPhoneNumber': '+91 87654 32100',
            'websiteUri': 'javascript:void(0)',
        }
        response = Mock()
        response.json.return_value = {'places': [place]}
        with patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': 'server-key'}), patch.object(
            shops, 'mapped_shops'
        ) as osm, patch.object(shops.requests, 'post', return_value=response) as google:
            result = self.get(lat=10, lng=20, kind='bike')
            osm.assert_not_called()
            self.assertIn('motorbike', google.call_args.kwargs['json']['textQuery'])
            row = result.json['items'][0]
            self.assertEqual(row['rating'], 4.6)
            self.assertFalse(row['open_now'])
            self.assertNotIn('website', row)
            self.assertNotIn('url', row)
            self.assertNotIn(b'server-key', result.data)
            self.assertEqual(row['phone'], '+918765432100')
            google.side_effect = shops.requests.Timeout()
            osm.return_value = []
            fallback = self.get(lat=10, lng=20)
            self.assertEqual(fallback.status_code, 200)
            self.assertTrue(fallback.json['remote_filters'])
            osm.assert_called_once()

    def test_area_and_device_search_named_shops_only(self):
        def feature(name, kind, lat):
            return {
                'properties': {
                    'name': name,
                    'osm_key': 'amenity',
                    'osm_value': kind,
                    'street': 'Main Road',
                    'city': 'Pune',
                },
                'geometry': {'coordinates': [73.85, lat]},
            }

        result = {
            'features': [
                feature('Car shop', 'car_rental', 18.59),
                feature('Scooter shop', 'scooter_rental', 18.53),
                feature('Scooter shop', 'scooter_rental', 18.5301),
                feature('Repair only', 'car_repair', 18.51),
                feature('Car Showroom', 'car_rental', 18.51),
                feature('', 'car_rental', 18.505),
                feature('Far', 'car_rental', 28.52),
            ]
        }
        with patch.object(shops, 'resolve_area', return_value=((18.52, 73.85), 'Pune')), patch.object(
            shops, '_get', return_value=result
        ) as provider:
            for params in [dict(area='Pune'), dict(lat='18.52001', lng='73.85')]:
                response = self.get(**params)
                self.assertEqual(response.status_code, 200)
                items = response.json['items']
                self.assertEqual([row['name'] for row in items], ['Scooter shop', 'Car shop'])
                self.assertTrue(all('url' not in row for row in items))
                self.assertAlmostEqual(items[0]['distance_km'], 1.112, places=3)
                self.assertEqual(items[0]['address'], 'Main Road, Pune')
            self.assertEqual(provider.call_count, 1)

    def test_nearby_storefront_takes_priority_and_other_branch_keeps_directions(self):
        public = dict(
            name='Shop One',
            source='quickrent',
            lat=18.52,
            lng=73.85,
            url='/shops/one',
            city='Pune',
            address='Road',
        )
        other = dict(name='SHOP ONE', lat=18.5201, lng=73.85, source='openstreetmap')
        rows = shops.merge_shops([public], [other, dict(other, lat=18.54)], (18.52, 73.85))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['url'], '/shops/one')
        self.assertNotIn('url', rows[1])

    def test_overpass_building_fallback(self):
        response = Mock()
        response.json.return_value = {
            'elements': [
                {
                    'center': {'lat': 18.52, 'lon': 73.85},
                    'tags': {'amenity': 'motorcycle_rental', 'name': 'A shop', 'addr:city': 'Pune'},
                }
            ]
        }
        with patch.object(shops, 'photon_shops', side_effect=ValueError), patch.object(
            shops.requests, 'get', return_value=response
        ):
            item = self.get(lat=18.52, lng=73.85).json['items'][0]
            self.assertEqual(
                (item['name'], item['kind'], item['source']), ('A shop', 'Motorbike rental', 'openstreetmap')
            )

    def test_provider_failure_empty_result_and_bad_inputs_are_distinct(self):
        with patch.object(shops, 'nearby', return_value=None) as provider:
            for params in [{}, {'area': ' '}, {'lat': 91, 'lng': 1}, {'lat': 'nan', 'lng': 1}, {'lng': 3}]:
                self.assertEqual(self.get(**params).status_code, 400)
            provider.assert_not_called()
            self.assertEqual(self.get(lat=1, lng=2).status_code, 503)
            provider.return_value = []
            self.assertEqual(self.get(lat=1, lng=2).json['items'], [])
            with patch.object(shops, 'resolve_area', return_value=(None, None)):
                self.assertEqual(self.get(area='Unknown').status_code, 404)

    def test_optional_places_fallback_excludes_closed_shops_and_credentials(self):
        row = dict(
            displayName={'text': 'Rider Fleet'},
            primaryType='car_rental',
            location={'latitude': 10, 'longitude': 20},
            id='place',
            businessStatus='OPERATIONAL',
        )
        response = Mock()
        response.json.return_value = {'places': [row, dict(row, businessStatus='CLOSED_PERMANENTLY')]}
        with patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': 'server-key'}), patch.object(
            shops, 'mapped_shops', return_value=[]
        ), patch.object(shops.requests, 'post', return_value=response):
            result = self.get(lat=10, lng=20)
            self.assertEqual(len(result.json['items']), 1)
            self.assertEqual(result.json['items'][0]['place_id'], 'place')
            self.assertNotIn(b'server-key', result.data)

    def test_google_results_require_rental_evidence_and_correct_category(self):
        def place(name, primary=None, types=()):
            return dict(displayName={'text': name}, primaryType=primary, types=list(types),
                        location={'latitude': 10, 'longitude': 20})

        response = Mock()
        response.json.return_value = {'places': [
            place('City Motors', 'car_dealer', ('car_dealer', 'car_rental')),
            place('Acme Car Showroom', None, ('car_rental',)),
            place('Unnamed Results', None, ('establishment',)),
            place('Auto Service Centre', 'car_repair', ('car_rental',)),
            place('Bluebird', 'car_rental', ('car_rental',)),
            place('Big Wheel Scooter Rentals'),
            place('Roadtrip Motorbike Rentals'),
            place('Raja Self Drive Cars'),
        ]}
        with patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': 'server-key'}), patch.object(
            shops.requests, 'post', return_value=response
        ) as provider:
            all_rows = self.get(lat=10, lng=20).json['items']
            self.assertEqual({row['name'] for row in all_rows},
                             {'Bluebird', 'Big Wheel Scooter Rentals', 'Roadtrip Motorbike Rentals', 'Raja Self Drive Cars'})
            self.assertIn('places.primaryType', provider.call_args.kwargs['headers']['X-Goog-FieldMask'])
            scooter = self.get(lat=10, lng=20, kind='scooter').json['items']
            self.assertEqual([(row['name'], row['kind']) for row in scooter],
                             [('Big Wheel Scooter Rentals', 'Scooter rental')])
            cars = self.get(lat=10, lng=20, kind='car').json['items']
            self.assertEqual({row['name'] for row in cars}, {'Bluebird', 'Raja Self Drive Cars'})

    def test_showroom_only_places_fall_back_to_typed_open_map_rentals(self):
        response = Mock()
        response.json.return_value = {'places': [
            dict(displayName={'text': 'Pune Car Showroom'}, primaryType='car_dealer',
                 location={'latitude': 18.52, 'longitude': 73.85})
        ]}
        rental = dict(name='Local renter', kind='Car rental', lat=18.52, lng=73.85, source='openstreetmap')
        with patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': 'server-key'}), patch.object(
            shops.requests, 'post', return_value=response
        ), patch.object(shops, 'mapped_shops', return_value=[rental]) as mapped:
            rows = self.get(lat=18.52, lng=73.85).json['items']
            self.assertEqual([row['name'] for row in rows], ['Local renter'])
            mapped.assert_called_once()
