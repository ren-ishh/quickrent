"""Read-only deployment checks. Never return provider responses or credentials."""
import os
from functools import lru_cache
from time import monotonic

import requests

QUICKRENT_URL = 'https://bnggfnwqrwndjqwxawxc.supabase.co'


def check_production():
    url = os.getenv('SUPABASE_URL', '').rstrip('/')
    public = os.getenv('SUPABASE_KEY', '')
    server = os.getenv('SUPABASE_SERVICE_ROLE_KEY', '')
    if url != QUICKRENT_URL or not public or not server or server == public:
        return False
    if len(os.getenv('FLASK_SECRET_KEY', '').strip()) < 32:
        return False
    try:
        # Confirm server privileges against Auth even before table RLS is enabled.
        # Only inspect status codes. Never download the user list or follow redirects.
        for key, path in ((server, '/auth/v1/admin/users?per_page=1'),
                          (public, '/auth/v1/settings'),
                          (server, '/rest/v1/profiles?select=id&limit=0'),
                          (server, '/rest/v1/shop_profiles?select=id&limit=0'),
                          (public, '/rest/v1/marketplace_shops?select=id&limit=0')):
            headers = {'apikey': key}
            if not key.startswith('sb_'):
                headers['Authorization'] = 'Bearer ' + key
            with requests.get(url + path, headers=headers, stream=True, allow_redirects=False,
                              timeout=(3, 6)) as response:
                if response.status_code != 200:
                    return False
    except (requests.RequestException, ValueError, UnicodeError):
        return False
    return True


@lru_cache(maxsize=1)
def _ready(window):
    return check_production()


def production_ready():
    return _ready(int(monotonic() // 300))


if __name__ == '__main__' and os.getenv('VERCEL_ENV') == 'production':
    if not check_production():
        raise SystemExit('Production settings or Supabase connectivity check failed.')
