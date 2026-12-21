import os
import runpy
import unittest
from unittest.mock import MagicMock, patch
import requests
import release_checks as release


class DeploymentChecks(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, SUPABASE_URL=release.QUICKRENT_URL,
                              FLASK_SECRET_KEY='x' * 40, SUPABASE_KEY='sb_publishable_test',
                              SUPABASE_SERVICE_ROLE_KEY='sb_secret_test')
        settings.start()
        self.addCleanup(settings.stop)

    def test_application_constructs_a_real_synchronous_provider_client(self):
        import app
        with patch.object(app, 'SUPABASE_URL', 'https://example.supabase.co'), patch.object(
            app, 'SUPABASE_KEY', 'sb_publishable_test'
        ), patch.dict(os.environ):
            os.environ.pop('ALL_PROXY', None)
            os.environ.pop('all_proxy', None)
            client = app.new_supabase()
        self.assertIsNotNone(client.auth)
        self.assertIsNotNone(client.postgrest)

    @patch('release_checks.requests.get')
    def test_missing_or_misdirected_settings_do_not_send_a_key(self, get):
        for setting, value in [('SUPABASE_URL','https://example.org'), ('SUPABASE_KEY',''),
                               ('SUPABASE_SERVICE_ROLE_KEY','sb_publishable_test'), ('FLASK_SECRET_KEY','short')]:
            with patch.dict(os.environ, {setting:value}):
                self.assertFalse(release.check_production())
        get.assert_not_called()

    @patch('release_checks.requests.get')
    def test_service_auth_required_and_no_redirects(self, get):
        response = get.return_value.__enter__.return_value
        response.status_code = 403
        self.assertFalse(release.check_production())
        response.status_code = 200
        self.assertTrue(release.check_production())
        for call in get.call_args_list:
            self.assertFalse(call.kwargs['allow_redirects'])
            self.assertTrue(call.kwargs['stream'])
        get.side_effect = requests.Timeout()
        self.assertFalse(release.check_production())


    @patch('release_checks.requests.get')
    def test_missing_public_owner_schema_prevents_a_production_release(self, get):
        def check(url, **kw):
            response = MagicMock()
            response.__enter__.return_value.status_code = 404 if 'marketplace_shops' in url else 200
            return response
        get.side_effect = check
        self.assertFalse(release.check_production())

    def test_default_on_only_for_original_production_and_off_switch_still_works(self):
        with patch.dict(os.environ, {'VERCEL':'1','VERCEL_ENV':'production'}):
            os.environ.pop('QUICKRENT_MARKETPLACE_ENABLED', None)
            self.assertTrue(runpy.run_path('config.py')['MARKETPLACE_ENABLED'])
            with patch.dict(os.environ, {'QUICKRENT_MARKETPLACE_ENABLED':'0'}):
                self.assertFalse(runpy.run_path('config.py')['MARKETPLACE_ENABLED'])
            with patch.dict(os.environ, {'SUPABASE_URL':'https://example.supabase.co'}):
                self.assertFalse(runpy.run_path('config.py')['MARKETPLACE_ENABLED'])
            with patch.dict(os.environ, {'VERCEL_ENV':'preview'}):
                self.assertFalse(runpy.run_path('config.py')['MARKETPLACE_ENABLED'])
