import os
from secrets import token_urlsafe
from dotenv import load_dotenv
from release_checks import QUICKRENT_URL

load_dotenv()

SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_KEY = os.environ.get('SUPABASE_KEY')
SUPABASE_SERVICE_ROLE_KEY = os.environ.get('SUPABASE_SERVICE_ROLE_KEY')
FLASK_SECRET_KEY = os.environ.get('FLASK_SECRET_KEY')
PRODUCTION = os.environ.get('QUICKRENT_ENV') == 'production' or bool(os.environ.get('VERCEL'))
if PRODUCTION and len(FLASK_SECRET_KEY or '') < 32:
    raise RuntimeError('Set a unique FLASK_SECRET_KEY of at least 32 characters for hosted QuickRent.')
FLASK_SECRET_KEY = FLASK_SECRET_KEY or token_urlsafe(48)

# Admin email — must match the user you created in Supabase Auth
ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', 'admin@quickrent.in')

SENDGRID_API_KEY   = os.getenv("SENDGRID_API_KEY")
SENDGRID_FROM_EMAIL = os.getenv("SENDGRID_FROM_EMAIL")
# The original production project completed the owner schema cutover.
# Other hosted deployments stay off unless they explicitly opt in.
QUICKRENT_LIVE = os.environ.get('VERCEL_ENV') == 'production' and (SUPABASE_URL or '').rstrip('/') == QUICKRENT_URL
MARKETPLACE_ENABLED = os.environ.get(
    'QUICKRENT_MARKETPLACE_ENABLED', '1' if QUICKRENT_LIVE or not PRODUCTION else '0'
) == '1'

if PRODUCTION and MARKETPLACE_ENABLED and (
    not (SUPABASE_SERVICE_ROLE_KEY or '').strip() or SUPABASE_SERVICE_ROLE_KEY == SUPABASE_KEY
):
    raise RuntimeError('Configure a distinct server-only Supabase key before enabling the marketplace.')
