import os
import unittest
from unittest.mock import Mock, patch

from flask import Flask
import local_shops as shops


class LocalShopsTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.add_url_rule('/api/customer/nearby-shops', view_func=shops.search)
        self.client = self.app.test_client()
        shops.mapped_shops.cache_clear()
        self.addCleanup(shops.mapped_shops.cache_clear)

    def get(self, **params):
        return self.client.get('/api/customer/nearby-shops', query_string=params)

    def test_area_and_device_search_named_shops_only(self):
        def feature(name, kind, lat):
            return {'properties': {'name':name, 'osm_key':'amenity', 'osm_value':kind,
                    'street':'Main Road', 'city':'Pune'}, 'geometry':{'coordinates':[73.85,lat]}}
        result = {'features':[feature('Car shop','car_rental',18.59),
                  feature('Scooter shop','scooter_rental',18.53),
                  feature('Scooter shop','scooter_rental',18.5301),
                  feature('Repair only','car_repair',18.51),
                  feature('','car_rental',18.505),feature('Far','car_rental',28.52)]}
        with patch.object(shops, 'resolve_area', return_value=((18.52,73.85),'Pune')), patch.object(
                shops,'_get',return_value=result) as provider:
            for params in [dict(area='Pune'),dict(lat='18.52001',lng='73.85')]:
                response = self.get(**params)
                self.assertEqual(response.status_code,200)
                items = response.json['items']
                self.assertEqual([row['name'] for row in items],['Scooter shop','Car shop'])
                self.assertTrue(all('url' not in row for row in items))
                self.assertEqual(items[0]['distance_km'],1.1)
                self.assertEqual(items[0]['address'],'Main Road, Pune')
            self.assertEqual(provider.call_count,1)

    def test_nearby_storefront_takes_priority_and_other_branch_keeps_directions(self):
        public = dict(name='Shop One', source='quickrent',lat=18.52,lng=73.85,
                      url='/shops/one', city='Pune',address='Road')
        other = dict(name='SHOP ONE',lat=18.5201,lng=73.85, source='openstreetmap')
        rows = shops.merge_shops([public], [other, dict(other,lat=18.54)], (18.52,73.85))
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['url'], '/shops/one')
        self.assertNotIn('url', rows[1])

    def test_overpass_building_fallback(self):
        response = Mock()
        response.json.return_value = {'elements':[{'center':{'lat':18.52,'lon':73.85},
            'tags':{'amenity':'motorcycle_rental','name':'A shop','addr:city':'Pune'}}]}
        with patch.object(shops, 'photon_shops', side_effect=ValueError), patch.object(
                shops.requests, 'get', return_value=response):
            item = self.get(lat=18.52,lng=73.85).json['items'][0]
            self.assertEqual((item['name'],item['kind'],item['source']),
                             ('A shop','Motorbike rental','openstreetmap'))

    def test_provider_failure_empty_result_and_bad_inputs_are_distinct(self):
        with patch.object(shops, 'nearby', return_value=None) as provider:
            for params in [{},{'area':' '},{'lat':91,'lng':1},{'lat':'nan','lng':1},{'lng':3}]:
                self.assertEqual(self.get(**params).status_code,400)
            provider.assert_not_called()
            self.assertEqual(self.get(lat=1,lng=2).status_code,503)
            provider.return_value=[]
            self.assertEqual(self.get(lat=1,lng=2).json['items'],[])
            with patch.object(shops,'resolve_area',return_value=(None,None)):
                self.assertEqual(self.get(area='Unknown').status_code,404)

    def test_optional_places_fallback_excludes_closed_shops_and_credentials(self):
        row = dict(displayName={'text':'Rental'},location={'latitude':10,'longitude':20},
                   id='place',businessStatus='OPERATIONAL')
        response = Mock()
        response.json.return_value={'places':[row,dict(row,businessStatus='CLOSED_PERMANENTLY')]}
        with patch.dict(os.environ,{'GOOGLE_MAPS_API_KEY':'server-key'}), patch.object(
                shops,'mapped_shops',return_value=[]), patch.object(shops.requests,'post',return_value=response):
            result = self.get(lat=10,lng=20)
            self.assertEqual(len(result.json['items']),1)
            self.assertEqual(result.json['items'][0]['place_id'],'place')
            self.assertNotIn(b'server-key',result.data)
