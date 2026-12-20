'use strict';

const payButton = document.getElementById('pay-booking');
if (payButton) {
  const statusNode = document.getElementById('checkout-status');
  let checkoutBusy = false;
  let checkoutLoader;
  function loadCheckout() {
    if (typeof window.Razorpay === 'function') return Promise.resolve(window.Razorpay);
    if (checkoutLoader) return checkoutLoader;
    checkoutLoader = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'https://checkout.razorpay.com/v1/checkout.js';
      script.async = true;
      const timeout = setTimeout(() => {
        script.remove();
        reject(new Error('The checkout provider took too long to respond.'));
      }, 12000);
      script.onload = () => {
        clearTimeout(timeout);
        if (typeof window.Razorpay === 'function') resolve(window.Razorpay);
        else reject(new Error('The checkout provider did not load.'));
      };
      script.onerror = () => {
        clearTimeout(timeout);
        script.remove();
        reject(new Error('Could not load the checkout provider.'));
      };
      document.head.append(script);
    }).catch(error => { checkoutLoader = null; throw error; });
    return checkoutLoader;
  }
  function setStatus(text) { statusNode.textContent = text; }
  function unlock() { checkoutBusy = false; payButton.disabled = false; }
  async function send(path, body) {
    const response = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Accept': 'application/json'},
      body: JSON.stringify(body),
    });
    let info;
    try { info = await response.json(); }
    catch (_) { throw new Error('Checkout could not be confirmed. Review the booking before trying again.'); }
    if (!response.ok || !info.success) throw new Error(info.error || 'Checkout is temporarily unavailable.');
    return info;
  }
  payButton.addEventListener('click', async () => {
    if (checkoutBusy) return;
    checkoutBusy = true;
    payButton.disabled = true;
    setStatus('Opening checkout…');
    const bookingId = payButton.dataset.bookingId;
    try {
      const Checkout = await loadCheckout();
      const order = await send('/api/customer/payment/create', {booking_id: bookingId});
      const customer = JSON.parse(document.getElementById('checkout-customer').textContent);
      let verifying = false;
      const widget = new Checkout({
        key: order.key_id, order_id: order.order_id, amount: order.amount, currency: order.currency,
        name: 'QuickRent', description: 'Vehicle rental', prefill: customer, theme: {color: '#146348'},
        modal: {ondismiss: () => {
          if (verifying) return;
          setStatus('Checkout was closed. Check your booking if you already attempted a payment.');
          // Refreshing re-reads the booking before offering another order.
        }},
        handler: async result => {
          if (verifying) return;
          verifying = true;
          setStatus('Checking payment confirmation…');
          try {
            await send('/api/customer/payment/verify', {
              booking_id: bookingId,
              razorpay_order_id: result.razorpay_order_id,
              razorpay_payment_id: result.razorpay_payment_id,
              razorpay_signature: result.razorpay_signature,
            });
            window.location.reload();
          } catch (error) {
            setStatus(error.message + ' Check this booking before paying again.');
          }
        },
      });
      widget.open();
      setStatus('');
    } catch (error) {
      setStatus(error.message || 'Checkout is temporarily unavailable.');
      unlock();
    }
  });
}
