const test = require('node:test');
const assert = require('node:assert/strict');
const {parseShopLocation: parse} = require('../static/js/shop-location.js');
test('explicit coordinates and Google Maps pins fill the public pickup point', () => {
  assert.deepEqual(parse('18.52, 73.85'), {lat:18.52,lng:73.85});
  assert.deepEqual(parse('-12.4, -122.1'), {lat:-12.4,lng:-122.1});
  assert.deepEqual(parse('https://www.google.com/maps/search/?api=1&query=18.52%2C73.85'), {lat:18.52,lng:73.85});
  assert.deepEqual(parse('https://www.google.co.in/maps/place/Shop/@0,0,12z/data=!3d18.52!4d73.85'), {lat:18.52,lng:73.85});
});
test('no short link, misleading host, camera position, private credentialed URL, or invalid coordinate is accepted', () => {
  for (const value of ['https://maps.app.goo.gl/abc','https://www.google.com.evil.test/maps?q=1,2',
      'https://www.google.com/maps/@18.52,73.85,17z','https://www.google.com/maps?ll=18.52,73.85',
      'https://me:secret@www.google.com/maps?q=1,2','http://www.google.com/maps?q=1,2',
      '91,0','0,181','NaN,0','12.5','https://www.google.com/maps?q=91,10']) {
    assert.equal(parse(value), null, value);
  }
});
