# QuickRent

QuickRent helps riders find nearby car, bike, and scooter rentals and gives rental shops a workspace to manage vehicles and bookings.

**[Open QuickRent](https://quickrent.vercel.app/)** · [Explore nearby rentals](https://quickrent.vercel.app/customer/explore)

## What you can do

| Area | What it's for |
| --- | --- |
| [Customer](https://quickrent.vercel.app/customer/dashboard) | Explore nearby rental shops and use a customer account to manage bookings, saved vehicles, and invoices. |
| [Shop Owner](https://quickrent.vercel.app/vehicles) | Use the staff workspace to manage vehicle inventory and incoming bookings. |
| [Admin Panel](https://quickrent.vercel.app/dashboard) | View an overview of fleet activity, bookings, and revenue with a staff account. |

You can try Explore without an account. Allow location access to search near you, or search by area. Directory results help you find shops; they don't guarantee that a vehicle is available to book. Signed-out dashboards may show empty data.

## Built with

- **Flask and Jinja** for server routes and templates
- **Supabase** for authentication and application data
- **Tailwind CSS and vanilla JavaScript** for the interface
- **Google Places and open map data** for local shop discovery
- **Razorpay and SendGrid** integrations for payments and email
- **Vercel** for hosting

## Run locally

```bash
git clone https://github.com/ren-ishh/quickrent.git
cd quickrent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set `SUPABASE_URL`, `SUPABASE_KEY`, and a strong `FLASK_SECRET_KEY` in `.env`. Use a Supabase development project with the QuickRent schema. Set `ADMIN_EMAIL` to the development admin's Supabase Auth email if you're testing staff access. Never commit credentials or use production data for local testing.

`GOOGLE_MAPS_API_KEY` is optional. Without it, Explore uses open map and directory data. For payment or email testing, use test credentials.

```bash
python -m flask --app app run
```

Open [localhost:5000](http://localhost:5000). To rebuild front-end assets after editing their source, run `npm ci && npm run build:assets`.

## Run tests

```bash
python -m unittest discover -s tests
```

See [data sources and attribution](static/data/SOURCES.md) for the shop directory.
