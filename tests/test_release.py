import os
import unittest
from unittest.mock import patch
import requests
import release_checks as release


class DeploymentChecks(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, SUPABASE_URL=release.QUICKRENT_URL,
                              FLASK_SECRET_KEY='x' * 40, SUPABASE_KEY='sb_publishable_test',
                              SUPABASE_SERVICE_ROLE_KEY='sb_secret_test')
        settings.start()
        self.addCleanup(settings.stop)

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
