const { readFileSync } = require('node:fs');
const { runInNewContext } = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');

const template = readFileSync(require('node:path').resolve(__dirname, '../templates/customer/vehicles.html'), 'utf8');
const route = template.slice(template.indexOf('function greatCircleKm'), template.indexOf("map.on('click'"));
const submit = template.slice(template.indexOf('async function bkSubmit'), template.indexOf('/* ═══ TOAST'));
function fixture(fetch) {
  const nodes = new Map();
  const get = (id) => {
    if (!nodes.has(id)) nodes.set(id, { style: {}, hidden: true, classList: { add() {} } });
    return nodes.get(id);
  };
  get('bkStart').value = '2027-01-01';
  get('bkEnd').value = '2027-01-03';
  get('bkCheckBookings').href = '/customer/bookings';
  const scope = {
    document: { getElementById: get }, fetch, setTimeout, clearTimeout, AbortController,
    HAS_MAP: false, bookingSubmission: 'ready', currentDistanceKm: null, currentDurationMinutes: null,
    selId: 'car-1', pickupPoint: { label: 'A', lat: 0, lng: 0 }, dropoffPoint: { label: 'B', lat: 0, lng: 1 },
    bkShowStep() {}, bkClose() {}, toast() {},
  };
  runInNewContext(route + submit, scope);
  return { scope, get };
}

test('route preview uses a local estimate by default, and falls back when routing data is unusable', async () => {
  let requests = 0;
  const { scope, get } = fixture(async () => {
    requests++;
    return { ok: true, json: async () => ({ code: 'Ok', routes: [{ distance: null, duration: 20 }] }) };
  });
  await scope.calculateRouteDistance();
  assert.equal(requests, 0);
  assert.ok(scope.currentDistanceKm > 100);
  const estimate = scope.currentDistanceKm;
  await scope.calculateRouteDistance(true);
  assert.equal(requests, 1);
  assert.equal(scope.currentDistanceKm, estimate);
  assert.match(get('routeSummary').innerHTML, /driving route unavailable/);
});

test('an uncertain booking response blocks a repeat and links to My Bookings', async () => {
  let requests = 0;
  const { scope, get } = fixture(async () => {
    requests++;
    return { status: 503 };
  });
  await Promise.all([scope.bkSubmit(), scope.bkSubmit()]);
  await scope.bkSubmit();
  assert.equal(requests, 1);
  assert.equal(get('bkConfirm').disabled, true);
  assert.equal(get('bkCheckBookings').hidden, false);
  assert.match(get('bkErr').textContent, /whether your request was saved/);
});

test('an explicit booking rejection leaves the rider able to fix the details', async () => {
  const { scope, get } = fixture(async () => ({
    status: 409, ok: false, json: async () => ({ success: false, error: 'Vehicle unavailable' }),
  }));
  await scope.bkSubmit();
  assert.equal(get('bkConfirm').disabled, false);
  assert.equal(get('bkCheckBookings').hidden, true);
  assert.equal(get('bkErr').textContent, 'Vehicle unavailable');
});

test('an expired session gives riders a sign-in path without resubmitting', async () => {
  const { scope, get } = fixture(async () => ({
    status: 401, ok: false, json: async () => ({ success: false }),
  }));
  await scope.bkSubmit();
  assert.equal(get('bkConfirm').disabled, true);
  assert.equal(get('bkCheckBookings').hidden, false);
  assert.match(get('bkErr').textContent, /session ended/);
});
