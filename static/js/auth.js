'use strict';

for (const button of document.querySelectorAll('[data-password-toggle]')) {
  const input = document.getElementById(button.getAttribute('aria-controls'));
  if (!input || input.type !== 'password') continue;
  button.hidden = false;
  button.addEventListener('click', () => {
    const shown = input.type !== 'password';
    input.type = shown ? 'password' : 'text';
    button.textContent = shown ? 'Show' : 'Hide';
    button.setAttribute('aria-pressed', String(!shown));
  });
  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    input.type = 'password';
    input.value = '';
    button.textContent = 'Show';
    button.setAttribute('aria-pressed', 'false');
  });
}

for (const form of document.querySelectorAll('[data-auth-form]')) {
  const submit = form.querySelector('button[type=submit]');
  if (!submit) continue;
  const original = submit.textContent.trim();
  form.addEventListener('submit', event => {
    if (submit.disabled) { event.preventDefault(); return; }
    submit.disabled = true;
    submit.textContent = form.dataset.progress || 'Please wait…';
  });
  window.addEventListener('pageshow', () => {
    submit.disabled = false;
    submit.textContent = original;
  });
}
