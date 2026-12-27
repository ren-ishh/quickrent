// Explore shows the list first. Home opens the map as the section comes into view. GPS stays opt-in.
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

  const grid = document.querySelector('.discover-grid');
  const homeDiscovery = grid.closest('[data-home-discovery]');
  let autoOpenHomeMap = Boolean(homeDiscovery);
  const form = get('shopSearch');
  const filters = get('shopFilters');
  const locationButton = get('findNearbyShops');
  const options = get('areaOptions');
  const order = get('shopOrder');
  const toggleMap = get('toggleMap');
  const open = get('openShops');
  const api = '/api/customer/nearby-shops';
  let latest, category = '', openOnly = false, optionIndex = -1, suggestTimer, hintController;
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
  let map, pins, mapAssets, controller, previous, revision = 0;

  const leafletBase = 'https://unpkg.com/leaflet@1.9.4/dist/';
  function loadMapAsset(tag, attributes) {
    const asset = document.createElement(tag);
    Object.assign(asset, attributes, {crossOrigin:'anonymous'});
    return new Promise((resolve, reject) => {
      const fail = () => { clearTimeout(timer); asset.remove(); reject(new Error('Map asset unavailable')); };
      const timer = setTimeout(fail, 6000);
      asset.onload = () => { clearTimeout(timer); resolve(asset); };
      asset.onerror = fail;
      document.head.append(asset);
    });
  }

  async function prepareMap() {
    if (map) return;
    if (!mapAssets) {
      mapAssets = Promise.allSettled([
        loadMapAsset('link', {rel:'stylesheet', href:leafletBase+'leaflet.css'}),
        loadMapAsset('script', {src:leafletBase+'leaflet.js'})
      ]).then(assets => {
        if (!assets.every(item => item.status==='fulfilled')) {
          assets.forEach(item => item.value?.remove());
          mapAssets = null;
          throw new Error('Map unavailable');
        }
      });
    }
    await mapAssets;
    const unavailable = get('mapError');
    unavailable.hidden = true;
    map = L.map('minimap', { scrollWheelZoom:false, zoomControl:false }).setView([20.5937,78.9629], 4);
    L.control.zoom({position:'topright'}).addTo(map);
    pins = L.layerGroup().addTo(map);
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>', maxZoom:19
    }).addTo(map);
    let loaded = false;
    tiles.on('tileload', () => { loaded = true; get('mapError').hidden = true; });
    tiles.on('load', () => { unavailable.hidden = loaded; });
    map.on('dragend', () => { searchMap.hidden = false; });
  }

  function element(tag, text, className) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    el.textContent = text;
    return el;
  }
  function symbol(name) {
    const paths = {
      directions:'M12 2 22 12 12 22 2 12Z M8 15v-4h8m-3-3 3 3-3 3',
      call:'M5 3h4l2 5-3 2a14 14 0 0 0 6 6l2-3 5 2v4a2 2 0 0 1-2 2C10 21 3 14 3 5a2 2 0 0 1 2-2Z',
      website:'M13 4h7v7m0-7L9 15m1-10H4v15h15v-6',
      map:'m3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2ZM9 3v16m6-14v16',
      place:'M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0ZM15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z'
    };
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    for (const [key,value] of Object.entries({width:16,height:16,viewBox:'0 0 24 24',fill:'none',
      stroke:'currentColor','stroke-width':1.8,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':true})) svg.setAttribute(key,value);
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('d', paths[name]);
    svg.append(path);
    return svg;
  }

  function link(title, url, icon, shop) {
    const anchor = element('a', title);
    anchor.href = url;
    if (icon) anchor.prepend(symbol(icon));
    if (shop) anchor.setAttribute('aria-label', title + ' · ' + shop.name);
    if (anchor.protocol === 'https:' || anchor.protocol === 'http:') {
      if (anchor.origin !== location.origin) {
        anchor.target = '_blank';
        anchor.rel = 'noopener noreferrer';
      }
    }
    return anchor;
  }

  function canPin(shop) {
    return map && shop.source !== 'google' && Number.isFinite(shop.lat) && Number.isFinite(shop.lng);
  }

  function showMap(visible) {
    grid.classList.toggle('list-only', !visible);
    toggleMap.setAttribute('aria-expanded', String(visible));
    toggleMap.replaceChildren(symbol('map'), visible ? 'Hide map' : 'Map');
    if (visible) map?.invalidateSize({pan:false});
  }

  function renderShop(shop, index) {
    const row = element('article', '', 'shop-row');
    const bookable = shop.source === 'quickrent' && shop.url;
    const title = element(canPin(shop) ? 'button' : 'div', shop.name, 'shop-title');
    if (canPin(shop)) title.prepend(element('span',String(index+1),'pin-number'));
    const heading = element('div', '', 'shop-name-line');
    heading.append(title);
    if (shop.distance_km != null) {
      const km = shop.distance_km;
      heading.append(element('span', km < 1 ? Math.round(km*1000) + ' m' : km.toFixed(1) + ' km', 'shop-distance'));
    }
    if (shop.area) row.append(element('p','Listed in ' + shop.area + ' · Exact pin unavailable','shop-area-label'));
    row.append(heading);
    const details = element('p','', 'shop-info');
    if (shop.rating != null) {
      const count = shop.review_count ? ' (' + Number(shop.review_count).toLocaleString() + ')' : '';
      details.append(element('span', '★ ' + Number(shop.rating).toFixed(1) + count, 'shop-rating'), ' · ');
    }
    details.append(bookable ? 'QuickRent · ' + shop.city : shop.kind);
    if (shop.open_now != null) details.append(shop.open_now ? ' · Open now' : ' · Closed');
    row.append(details);
    if (shop.address) row.append(element('p',shop.address,'shop-address'));
    if (shop.source === 'google') {
      row.append(element('p', ['Google Maps', ...(shop.attributions || [])].join(' · '), 'shop-source'));
    }
    const contact = element('div', '', 'shop-contact');
    if (bookable) {
      contact.append(link('View shop', shop.url, null, shop));
    } else if (typeof shop.profile_token === 'string' && shop.profile_token.length <= 12000) {
      // Navigate to a dedicated profile using only a signed, transient search
      // result. No extra provider call, persistent cache, or private GPS data.
      const profile = document.createElement('form');
      profile.method = 'post';
      profile.action = '/customer/shop-details';
      const token = document.createElement('input');
      token.type = 'hidden';
      token.name = 'profile_token';
      token.value = shop.profile_token;
      const button = element('button', 'View shop', 'shop-profile-action');
      button.type = 'submit';
      button.setAttribute('aria-label', 'View shop · ' + shop.name);
      profile.append(token, button);
      contact.append(profile);
    }
    const destination = shop.area ? shop.name + ', ' + shop.address : shop.lat + ',' + shop.lng;
    const target = new URLSearchParams({api:'1',destination});
    if (shop.place_id) target.set('destination_place_id', shop.place_id);
    contact.append(link('Directions', 'https://www.google.com/maps/dir/?' + target, 'directions', shop));
    // Keep contact buttons on the dedicated profile to simplify discovery.
    // If an older/partial provider response has no profile token, preserve
    // direct contact options instead of hiding useful actions.
    if (!shop.profile_token) {
      if (/^\+?\d{7,15}$/.test(shop.phone || '')) contact.append(link('Call', 'tel:' + shop.phone, 'call', shop));
      if (/^https?:\/\//i.test(shop.website || '')) contact.append(link('Website', shop.website, 'website', shop));
    }
    row.append(contact);
    results.append(row);
    if (!canPin(shop)) return;
    const marker = L.marker([shop.lat, shop.lng], {
      title:shop.name, alt:shop.name, icon:L.divIcon({className:'shop-pin', html:String(index+1), iconSize:[30,30]})
    }).addTo(pins);
    function select(fromPin) {
      results.querySelector('.selected')?.classList.remove('selected');
      get('minimap').querySelector('.focused')?.classList.remove('focused');
      row.classList.add('selected');
      marker.getElement()?.classList.add('focused');
      if (!fromPin) {
        showMap(true);
        map.setView(marker.getLatLng(), 16);
        marker.bindPopup(element('strong',shop.name)).openPopup();
      }
      (fromPin ? row : get('minimap')).scrollIntoView({block:'nearest'});
    }
    marker.on('click', () => select(true));
    title.onclick = () => select(false);
  }

  function reset(message) {
    controller?.abort();
    revision++;
    closeHints();
    latest = null;
    results.replaceChildren();
    pins?.clearLayers();
    retry.hidden = searchMap.hidden = more.hidden = credit.hidden = notice.hidden = true;
    toggleMap.hidden = order.hidden = open.hidden = filters.hidden = true;
    status.textContent = message;
    status.parentElement.setAttribute('aria-busy', 'true');
  }
  function done() {
    status.parentElement.removeAttribute('aria-busy');
  }
  function showSuggestions(cities) {
    suggestions.replaceChildren();
    const choices = new Set([...cities,'Law Gate','Bengaluru','Chennai','Pune','Kochi','Mumbai','Hyderabad','Delhi']);
    for (const city of [...choices].slice(0,12)) {
      const button = element('button',city);
      button.type = 'button';
      button.onclick = () => { input.value=city; search({area:city}); };
      suggestions.append(button);
    }
  }

  function mapLink(params) {
    more.hidden = Boolean(params.all);
    const place = params.area ? (latest?.label || params.area) : params.lat + ',' + params.lng;
    const term = ({car:'car',bike:'motorbike',scooter:'scooter'})[category] || 'vehicle';
    more.href = 'https://www.google.com/maps/search/?' + new URLSearchParams({
      api:'1',query:term + ' rental shops near ' + place
    });
  }
  function eligible(item) {
    if (openOnly && item.open_now !== true) return false;
    if (!category || item.source === 'quickrent') return true;
    const types = {car:/\b(car|auto|suv|self[ -]drive)\b/i,bike:/bike|motorcycle|two[ -]wheeler|scoot/i,scooter:/scoot/i};
    return types[category].test(item.kind + ' ' + item.name);
  }
  function showCredit(items) {
    const sources = new Set(items.map(s=>s.source));
    credit.replaceChildren();
    if (sources.has('openstreetmap')) credit.append(link('© OpenStreetMap contributors','https://www.openstreetmap.org/copyright'));
    if (sources.has('overture')) {
      if (credit.childNodes.length) credit.append(' · ');
      credit.append(link('Overture Maps / Meta','/static/data/SOURCES.md'),' · ',
                    link('CDLA 2.0','/static/data/CDLA-Permissive-2.0.txt'));
    }
    if (credit.childNodes.length) credit.append('. Distances are approximate. Contact shops to confirm availability.');
    credit.hidden = !credit.childNodes.length;
  }
  function drawMap(items) {
    if (!map || grid.classList.contains('list-only')) return;
    const points = items.filter(canPin).map(s=>[s.lat,s.lng]);
    const {center} = latest;
    if (center) points.push([center.lat,center.lng]);
    if (points.length) map.fitBounds(points, {maxZoom:points.length>1 ? 14:11, padding:[32,32], animate:false});
    else map.setView([20.5937,78.9629],4,{animate:false});
  }

  function display() {
    const {center,items,label,radius_km} = latest;
    results.replaceChildren();
    pins?.clearLayers();
    const visible = items.filter(eligible);
    if (order.value==='rating') visible.sort((a,b)=>(b.rating || 0)-(a.rating || 0) || (b.review_count || 0)-(a.review_count || 0));
    const active = !previous.all;
    filters.hidden = !homeDiscovery && !active && !items.length;
    toggleMap.hidden = items.some(s=>s.source==='google');
    if (toggleMap.hidden) showMap(false);
    order.hidden = !items.some(s=>s.rating != null);
    open.hidden = !items.some(s=>s.open_now != null);
    open.setAttribute('aria-pressed',String(openOnly));
    for (const button of filters.querySelectorAll('[data-kind]')) {
      button.setAttribute('aria-pressed',String(category===button.dataset.kind));
    }
    mapLink(previous);
    const count = visible.length;
    if (!active && !count) status.textContent='Search an area or use your location to find rental shops.';
    else {
      const categoryName = ({car:'car',bike:'bike',scooter:'scooter'})[category] || '';
      const summary = [(count || 'No'), categoryName, count === 1 ? 'rental shop' : 'rental shops',
                        radius_km ? 'within ' + radius_km + ' km' : ''].filter(Boolean).join(' ');
      status.replaceChildren(element('strong',label),summary);
    }
    if (!count && active) {
      const suggestion = items.length ? 'Change the filters to see more results.' : 'Try a nearby area or check Google Maps.';
      results.append(element('p',suggestion,'shop-info'));
    }
    if (map && center) L.circleMarker(center,{radius:6,color:'white',fillColor:'#555',fillOpacity:1}).addTo(pins);
    visible.forEach(renderShop);
    drawMap(visible);
    showCredit(visible);
  }
  async function setMapVisible(visible) {
    if (!visible) {
      showMap(false);
      return;
    }
    showMap(true);
    if (map) { drawMap(latest.items.filter(eligible)); return; }
    toggleMap.disabled = true;
    const current = revision;
    try {
      await prepareMap();
      if (latest && current===revision) {
        map.invalidateSize({pan:false});
        display();
      }
    } catch {
      get('mapError').hidden = false;
    } finally {
      toggleMap.disabled = false;
    }
  }
  toggleMap.onclick = () => {
    autoOpenHomeMap = false;
    void setMapVisible(grid.classList.contains('list-only'));
  };
  order.onchange = display;
  open.onclick = () => { openOnly=!openOnly; display(); };
  filters.querySelectorAll('[data-kind]').forEach(button => {
    button.onclick = () => {
      if (category === button.dataset.kind) return;
      category = button.dataset.kind;
      if (latest.remote_filters) search({...previous,kind:category});
      else display();
    };
  });

  function showResults(data, params) {
    latest=data;
    storage.save(params.area);
    suggestions.hidden = !params.all;
    showSuggestions(data.cities);
    category=data.kind || '';
    openOnly=false;
    order.value='nearest';
    if (data.notice) {
      notice.textContent = data.notice;
      notice.hidden = retry.hidden = false;
    }
    display();
    if (autoOpenHomeMap && !toggleMap.hidden) {
      autoOpenHomeMap = false;
      void setMapVisible(true);
    }
  }

  function pointParams(lat, lng) {
    return {lat:lat.toFixed(4),lng:lng.toFixed(4)};
  }
  async function search(params) {
    reset('Finding rental shops…');
    const current = revision;
    controller = new AbortController();
    const active = controller;
    const timer = setTimeout(() => active.abort(), 26000);
    previous = params;
    all.hidden = Boolean(params.all);
    category = params.kind || '';
    mapLink(params);
    const encoded = new URLSearchParams(params);
    try {
      const byPoint = Boolean(params.lat);
      const response = await fetch(byPoint ? api : api+'?'+encoded, {
        signal:active.signal,cache:'no-store',method:byPoint?'POST':'GET',body:byPoint?encoded:undefined
      });
      const data = await response.json();
      if (current !== revision) return;
      if (data.needs_location) return locate(data.kind);
      if (!response.ok || !data.success) {
        status.textContent = data.error || 'Search unavailable.';
        retry.hidden = response.status < 500;
        suggestions.hidden=false;
        return;
      }
      showResults(data,params);
    } catch {
      if (current === revision) {
        status.textContent = 'Could not load shops. Check your connection and retry.';
        retry.hidden = false;
      }
    } finally {
      clearTimeout(timer);
      if (current===revision) done();
    }
  }

  function locate(kind='') {
    reset('Finding your location…');
    const current = revision;
    const unavailable = () => {
      if (current!==revision) return;
      done();
      status.textContent='Location unavailable. Enter a city or choose an area below.';
      suggestions.hidden=false;
      all.hidden=true;
    };
    if (!navigator.geolocation) return unavailable();
    navigator.geolocation.getCurrentPosition(pos => {
      if (current !== revision) return;
      input.value='';
      search({...pointParams(pos.coords.latitude,pos.coords.longitude),label:'Your location',kind});
    },unavailable,{enableHighAccuracy:true,timeout:10000,maximumAge:0});
  }
  retry.onclick = () => search(previous);
  searchMap.onclick = () => {
    if (!map) return;
    input.value='';
    search({...pointParams(map.getCenter().lat,map.getCenter().lng),label:'Map area',kind:category});
  };
  locationButton.onclick = () => locate();
  all.onclick = () => {input.value=''; search({all:1});};

  function closeHints() {
    clearTimeout(suggestTimer);
    hintController?.abort();
    optionIndex=-1;
    options.hidden=true;
    input.removeAttribute('aria-activedescendant');
    input.setAttribute('aria-expanded','false');
  }
  function useHint(item) {
    input.value=item.label;
    input.blur();
    search({...pointParams(item.lat,item.lng),area:item.label,label:item.label,kind:item.kind});
  }
  function showHints(items) {
    options.replaceChildren();
    optionIndex=-1;
    items.forEach((item,i)=>{
      const entry=element('div',item.label);
      entry.prepend(symbol('place'));
      entry.id='shop-option-'+i;
      entry.setAttribute('role','option');
      entry.onclick=()=>useHint(item);
      options.append(entry);
    });
    input.setAttribute('aria-expanded',String(items.length>0));
    options.hidden=!items.length;
  }
  input.addEventListener('input',()=>{
    closeHints();
    // A manual search always supersedes a pending permission prompt or request.
    if (!latest) {
      revision++;
      controller?.abort();
      done();
      status.textContent='Search an area or use your location.';
    }
    const query=input.value.trim();
    if (query.length<3) return;
    suggestTimer=setTimeout(async()=>{
      const pending=new AbortController();
      hintController=pending;
      try {
        const res=await fetch(api+'?'+new URLSearchParams({area:query,suggest:1}),{signal:pending.signal});
        const data=await res.json();
        if (res.ok && !pending.signal.aborted && input.value.trim()===query) showHints(data.items);
      } catch { /* Submitting the form still works. */ }
    },350);
  });
  input.addEventListener('keydown',event=>{
    if (event.key==='Escape') return closeHints();
    if (options.hidden || !['ArrowDown','ArrowUp','Enter'].includes(event.key)) return;
    if (event.key==='Enter') {
      if (optionIndex>=0) {
        event.preventDefault();
        options.children[optionIndex].click();
      }
      return;
    }
    event.preventDefault();
    optionIndex = (optionIndex + (event.key==='ArrowDown'?1:-1) + options.children.length) % options.children.length;
    Array.from(options.children).forEach((item,i)=>item.setAttribute('aria-selected',String(i===optionIndex)));
    input.setAttribute('aria-activedescendant',options.children[optionIndex].id);
    options.children[optionIndex].scrollIntoView({block:'nearest'});
  });
  document.addEventListener('pointerdown',event=>{ if(!event.target.closest('.shop-query')) closeHints(); });
  input.addEventListener('blur',()=>setTimeout(closeHints,200));
  form.onsubmit = event => {
    event.preventDefault();
    if (input.value.trim().length < 2) { input.focus(); return; }
    input.blur();
    search({area:input.value.trim()});
  };
  showSuggestions([]);
  const area = new URLSearchParams(location.search).get('area') || storage.read();
  input.value=area || '';
  function start() {
    if (revision) return; // don't replace a search the user already started
    if (area) search({area});
    else if (homeDiscovery || form.hasAttribute('data-marketplace')) search({all:1});
  }
  if (homeDiscovery && typeof IntersectionObserver === 'function') {
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      observer.disconnect();
      start();
    }, {rootMargin:'100px 0px'});
    observer.observe(homeDiscovery);
  } else start();
})();
