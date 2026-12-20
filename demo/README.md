# QuickRent test mode

Open `QuickRent-test-mode.html` in a JavaScript-enabled browser. On macOS, from the repository root:

```sh
open demo/QuickRent-test-mode.html
```

Choose **Customer**, **Shop Owner**, or **Admin Panel** without an account. Each button opens a dedicated demo route. Use **Back to roles** to switch; booking changes stay in the same tab. As Customer, request the available City Scooter. Switch to Shop Owner and accept the booking, then mark it complete. In Admin Panel, see the booking and each role's activity. Use **Reset sample data** to repeat.

This is a standalone, offline workflow demo. Its sample data is held in tab memory; reload to clear it. It sends no network requests and does not run Flask, Supabase, or Razorpay. It does not test live login, database rules, or payments and must not be used as the production login page.
