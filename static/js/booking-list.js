'use strict';

const cancelDialog = document.getElementById('cancel-booking-dialog');
if (cancelDialog) {
  const form = cancelDialog.querySelector('[data-cancel-form]');
  const confirm = cancelDialog.querySelector('[data-confirm-cancel]');
  const status = cancelDialog.querySelector('[data-cancel-status]');
  let trigger, pending = false;
  for (const button of document.querySelectorAll('[data-cancel-booking]')) {
    button.addEventListener('click', () => {
      if (pending) return;
      trigger = button;
      cancelDialog.querySelector('[data-cancel-ref]').textContent = button.dataset.bookingRef;
      status.hidden = true;
      if (typeof cancelDialog.showModal === 'function') cancelDialog.showModal();
    });
  }
  cancelDialog.addEventListener('cancel', event => { if (pending) event.preventDefault(); });
  cancelDialog.addEventListener('close', () => { trigger?.focus(); });
  form.addEventListener('submit', async event => {
    if (pending) { event.preventDefault(); return; }
    if (event.submitter !== confirm) return;
    event.preventDefault();
    if (!trigger?.dataset.bookingUrl) return;
    pending = true;
    for (const button of form.querySelectorAll('button')) button.disabled = true;
    confirm.textContent = 'Cancelling…';
    status.hidden = true;
    try {
      const response = await fetch(trigger.dataset.bookingUrl, {
        method: 'POST',
        headers: {'Content-Type':'application/json', 'Accept':'application/json'},
        body: '{}',
      });
      const data = await response.json();
      if (!response.ok || data.success !== true) throw new Error(data.error || 'Cancellation did not go through.');
      window.location.reload();
    } catch (error) {
      status.textContent = error instanceof SyntaxError
        ? 'Cancellation could not be confirmed. Check your bookings before retrying.'
        : error.message || 'Cancellation could not be confirmed.';
      status.hidden = false;
    } finally {
      pending = false;
      confirm.textContent = 'Cancel request';
      for (const button of form.querySelectorAll('button')) button.disabled = false;
    }
  });
}
