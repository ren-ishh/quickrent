if ('serviceWorker' in navigator) {
  const register = () => navigator.serviceWorker.register('/sw.js', {scope: '/'})
    .catch(() => { /* The website works normally without installation. */ });
  if (document.readyState === 'complete') register();
  else window.addEventListener('load', register, {once: true});
}
