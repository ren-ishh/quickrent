# Migrating QuickRent from Render to Vercel

## Step 1: Remove Render Deployment
1. Go to [Render Dashboard](https://render.com)
2. Select your "quickrent" service
3. Click **Settings** → **Delete Service** 
4. Confirm deletion

## Step 2: Deploy to Vercel

### Option A: Via Vercel Dashboard
1. Go to [Vercel](https://vercel.com) and log in
2. Click **New Project** → **Import Git Repository**
3. Connect your GitHub/GitLab/Bitbucket repo
4. Vercel will auto-detect Python framework
5. Click **Deploy**

### Option B: Via CLI
```bash
vercel login
vercel --prod
```

## Step 3: Add Environment Variables
Go to Vercel Project Settings → **Environment Variables** and add:

| Key | Value |
|---|---|
| `SUPABASE_URL` | Your Supabase project URL |
| `SUPABASE_KEY` | Your Supabase publishable/anon key |
| `SUPABASE_SERVICE_ROLE_KEY` | Optional trusted server key for customer provisioning and database access. Keep it server-side only and verify Supabase RLS before enabling it. |
| `FLASK_SECRET_KEY` | A unique random secret of at least 32 characters, stable across instances. Never copy a sample value. |
| `ADMIN_EMAIL` | `admin@quickrent.in` |
| `SENDGRID_API_KEY` | Your SendGrid API key |
| `SENDGRID_FROM_EMAIL` | `renish2024s@gmail.com` |
| `RAZORPAY_KEY_ID` | Your Razorpay key ID |
| `RAZORPAY_KEY_SECRET` | Your Razorpay key secret |

## Step 4: Verify Deployment
- Visit your Vercel URL
- Test login, vehicle bookings, payments
- Check that email notifications work (SendGrid)
- Verify Razorpay payments process

## Notes
- Vercel automatically sets the `PORT` environment variable - the Flask/gunicorn app will use it
- The `vercel.json` I created configures Flask framework detection
- Configure the environment variables for the features you enable; set a unique `FLASK_SECRET_KEY` before deploying. Existing sessions without an expiry will need to sign in again.
- The app uses `gunicorn app:app` as the production server (same as Render)
## Verify locally before a release

Run `python -m unittest discover -s tests -v` with the project dependencies installed. Tests use fake providers and never contact accounts or process payments. Verify customer provisioning and RLS with a test Supabase project, and verify checkout with Razorpay test credentials before shipping. Existing orders created before order-to-booking binding need reconciliation rather than a second payment. Database-level atomic booking allocation and payment reconciliation under concurrent callbacks are follow-up work.
