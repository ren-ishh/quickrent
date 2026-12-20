import os
from secrets import token_urlsafe
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_KEY = os.environ.get('SUPABASE_KEY')
FLASK_SECRET_KEY = os.environ.get('FLASK_SECRET_KEY') or (None if os.getenv('SUPABASE_SERVICE_ROLE_KEY') else token_urlsafe(32))

# Admin email — must match the user you created in Supabase Auth
ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', 'admin@quickrent.in')

SENDGRID_API_KEY   = os.getenv("SENDGRID_API_KEY")
SENDGRID_FROM_EMAIL = os.getenv("SENDGRID_FROM_EMAIL")