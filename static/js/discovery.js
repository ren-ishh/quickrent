// Home and Explore share a single query, map and list. GPS is opt-in.
(() => {
  const get = id => document.getElementById(id);
  const input = get('shopAreaQuery');
  const results = get('nearbyShopsResults');
  const status = get('shopStatus');
  const retry = get('shopRetry');
  const all = get('allShops');
  const searchMap = get('searchMap');
  const more = get('mapSearchLink');
  const credit = get('sourceCredit');
  const notice = get('shopNotice');
  const suggestions = document.querySelector('.shop-suggestions');

  const savedArea = 'qr.area';
  const storage = {
    read() { try { return sessionStorage.getItem(savedArea); } catch { return null; } },
    save(area) {
      try {
        if (area) sessionStorage.setItem(savedArea, area);
        else sessionStorage.removeItem(savedArea);
      } catch { /* Search works without storage. */ }
    }
  };
  let map, pins, controller, previous, revision = 0;

  if (window.L) {
    map = L.map('minimap', { scrollWheelZoom:false, zoomControl:false }).setView([20.5937,78.9629], 4);
    L.control.zoom({position:'topright'}).addTo(map);
    pins = L.layerGroup().addTo(map);
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>', maxZoom:19
    }).addTo(map);
    let loaded = false;
    tiles.on('tileload', () => { loaded = true; get('mapError').hidden = true; });
    tiles.on('load', () => { get('mapError').hidden = loaded; });
    map.on('dragend', () => { searchMap.hidden = false; });
  } else get('mapError').hidden = false;

  function element(tag, text, className) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    el.textContent = text;
    return el;
  }
  function renderShop(shop, index) {
    const row = element('article', '', 'shop-row');
    const bookable = shop.source === 'quickrent' && shop.url;
    const mapped = map && shop.source !== 'google';
    const label = element(mapped ? 'button' : 'div', (index+1) + '. ' + shop.name, 'shop-title');
    const distance = shop.distance_km == null ? '' : ' · ' + shop.distance_km.toFixed(1) + ' km';
    label.append(element('small', (bookable ? 'QuickRent · ' + shop.city : shop.kind) + distance));
    if (shop.address) label.append(element('small', shop.address));
    const contact = element('div', '', 'shop-contact');
    if (bookable) {
      const vehicles = element('a', 'View vehicles');
      vehicles.href = shop.url;
      vehicles.setAttribute('aria-label', 'View vehicles at ' + shop.name);
      contact.append(vehicles);
    }
    const directions = element('a', 'Directions');
    directions.target = '_blank';
    directions.rel = 'noopener noreferrer';
    const target = new URLSearchParams({api:'1', destination:shop.lat + ',' + shop.lng});
    if (shop.place_id) target.set('destination_place_id', shop.place_id);
    directions.href = 'https://www.google.com/maps/dir/?' + target;
    directions.setAttribute('aria-label', 'Directions to ' + shop.name);
    contact.append(directions);
    row.append(label, contact);
    results.append(row);
    if (!mapped) return;
    const marker = L.marker([shop.lat, shop.lng], {
      title:shop.name, alt:shop.name, icon:L.divIcon({className:'shop-pin', html:String(index+1), iconSize:[30,30]})
    }).addTo(pins);
    function select(fromPin) {
      results.querySelector('.selected')?.classList.remove('selected');
      get('minimap').querySelector('.focused')?.classList.remove('focused');
      row.classList.add('selected');
      marker.getElement()?.classList.add('focused');
      if (!fromPin) map.setView(marker.getLatLng(), 15);
      (fromPin ? row : get('minimap')).scrollIntoView({block:'nearest'});
    }
    marker.on('click', () => select(true));
    label.onclick = () => select(false);
  }

  function reset(message) {
    controller?.abort();
    revision++;
    results.replaceChildren();
    pins?.clearLayers();
    retry.hidden = searchMap.hidden = more.hidden = credit.hidden = notice.hidden = true;
    status.textContent = message;
  }
  function searchPoint(lat, lng) {
    input.value = '';
    search({lat:lat.toFixed(3), lng:lng.toFixed(3)});
  }
  function showSuggestions(cities) {
    suggestions.replaceChildren();
    const choices = new Set([...cities, 'Bengaluru', 'Chennai', 'Pune', 'Kochi', 'Mumbai', 'Hyderabad', 'Delhi']);
    for (const city of [...choices].slice(0, 12)) {
      const button = element('button', city);
      button.type = 'button';
      button.setAttribute('aria-pressed', String(input.value.trim().toLowerCase() === city.toLowerCase()));
      button.onclick = () => { input.value = city; search({area:city}); };
      suggestions.append(button);
    }
  }

  function showResults(data, params) {
    const {center, items, radius_km, label, cities} = data;
    storage.save(params.area);
    showSuggestions(cities);
    const range = radius_km ? ' within ' + radius_km + ' km' : '';
    status.textContent = params.all && !items.length
      ? 'Search an area or use your location to find rental shops.'
      : label + ' · ' + (items.length || 'No') + ' rental shop' + (items.length === 1 ? '' : 's') + range;
    if (data.notice) {
      notice.textContent = data.notice;
      notice.hidden = retry.hidden = false;
    }
    more.hidden = params.all || (items.length > 0 && !data.notice);
    if (map) {
      const points = items.filter(s => s.source !== 'google').map(s => [s.lat, s.lng]);
      if (center) {
        points.push([center.lat, center.lng]);
        L.circleMarker(center, {radius:6, color:'white', fillColor:'#555', fillOpacity:1}).addTo(pins);
      }
      if (points.length) map.fitBounds(points, {maxZoom:points.length > 1 ? 14 : 11, padding:[32,32], animate:false});
      else map.setView([20.5937,78.9629], 4, {animate:false});
    }
    items.forEach(renderShop);
    const local = items.find(shop => shop.source !== 'quickrent');
    if (local) {
      credit.hidden = false;
      credit.textContent = 'Local listings from ';
      const source = element('a', local.source === 'google' ? 'Google Maps' : '© OpenStreetMap contributors');
      source.href = local.source === 'google' ? 'https://maps.google.com/' : 'https://www.openstreetmap.org/copyright';
      credit.append(source);
    }
  }

  async function search(params) {
    reset('Looking for rental shops…');
    const current = revision;
    controller = new AbortController();
    const active = controller;
    const timer = setTimeout(() => active.abort(), 26000);
    previous = params;
    all.hidden = Boolean(params.all);
    if (!params.all) {
      const place = params.area || params.lat + ',' + params.lng;
      more.href = 'https://www.google.com/maps/search/?' + new URLSearchParams({
        api:'1', query:'vehicle rental shops near ' + place
      });
    }
    try {
      const response = await fetch('/api/customer/nearby-shops?' + new URLSearchParams(params),
                                   {signal:controller.signal, cache:'no-store'});
      const data = await response.json();
      if (current !== revision) return;
      if (!response.ok || !data.success) {
        status.textContent = data.error || 'Search unavailable.';
        retry.hidden = response.status < 500;
        more.hidden = Boolean(params.all);
        return;
      }
      showResults(data, params);
    } catch {
      if (current === revision) {
        status.textContent = 'Could not load shops. Check your connection and retry.';
        retry.hidden = false;
        more.hidden = Boolean(params.all);
      }
    } finally { clearTimeout(timer); }
  }
  retry.onclick = () => search(previous);
  searchMap.onclick = () => searchPoint(map.getCenter().lat, map.getCenter().lng);
  get('shopSearch').onsubmit = event => {
    event.preventDefault();
    if (input.value.trim().length < 2) { input.focus(); return; }
    input.blur();
    search({area:input.value.trim()});
  };
  all.onclick = () => { input.value = ''; search({all:1}); };
  get('findNearbyShops').onclick = () => {
    reset('Finding your location…');
    const current = revision;
    const unavailable = () => {
      if (current === revision) status.textContent = 'Location unavailable. Enter a city or move the map instead.';
    };
    if (!navigator.geolocation) return unavailable();
    navigator.geolocation.getCurrentPosition(pos => {
      if (current === revision) searchPoint(pos.coords.latitude, pos.coords.longitude);
    }, unavailable, {timeout:9000, maximumAge:120000});
  };
  showSuggestions([]);
  const area = new URLSearchParams(location.search).get('area') || storage.read();
  input.value = area || '';
  if (area) search({area});
  else if (get('shopSearch').hasAttribute('data-marketplace')) search({all:1});
})();
