"""Run from the repository root: python3 -m unittest discover pipeline/setup"""

import base64
import json
import subprocess
import tempfile
import unittest

import register_apps as r


class Manifests(unittest.TestCase):
    def test_apps_are_private_without_webhook(self):
        """Both manifests ask for a private app with the webhook off and no events."""
        for role in ("judge", "writer"):
            manifest = r.build_manifest("org/repo", "name", r.read_app_template(role), "http://x/done")
            self.assertIs(manifest["public"], False)
            self.assertIs(manifest["hook_attributes"]["active"], False)
            self.assertEqual(manifest["default_events"], [])

    def test_permissions_follow_the_setup_guide(self):
        """The writer cannot change workflows or set statuses; the judge cannot write code."""
        writer = r.read_app_template("writer")["default_permissions"]
        judge = r.read_app_template("judge")["default_permissions"]
        self.assertNotIn("workflows", writer)
        self.assertNotIn("statuses", writer)
        self.assertEqual(judge["contents"], "read")
        self.assertEqual(judge["statuses"], "write")

    def test_a_registered_app_must_match_its_manifest(self):
        """Other permissions or events than asked for stop the script."""
        manifest = r.build_manifest("org/repo", "name", r.read_app_template("judge"), None)
        app = {"slug": "x", "permissions": dict(manifest["default_permissions"]), "events": []}
        r.check_app_matches_manifest(app, manifest)
        for change in ({"permissions": {**app["permissions"], "workflows": "write"}}, {"events": ["push"]}):
            with self.assertRaises(r.SetupError):
                r.check_app_matches_manifest({**app, **change}, manifest)

    def test_the_form_page_escapes_the_manifest(self):
        """The manifest sits in an HTML attribute, so its quotes are escaped."""
        manifest = r.build_manifest("org/repo", 'a"b<c', r.read_app_template("judge"), None)
        page = r.build_form_page("org", manifest, "state")
        self.assertNotIn('a"b<c', page)
        self.assertIn("organizations/org/settings/apps/new?state=state", page)


class Installations(unittest.TestCase):
    def test_only_this_repository(self):
        """The installation must be on selected repositories, and on this one only."""
        selected, everything = {"repository_selection": "selected"}, {"repository_selection": "all"}
        self.assertIsNone(r.describe_installation_problem(selected, ["org/repo"], "org/repo"))
        self.assertIsNotNone(r.describe_installation_problem(everything, ["org/repo"], "org/repo"))
        self.assertIsNotNone(r.describe_installation_problem(selected, ["org/repo", "org/other"], "org/repo"))
        self.assertIsNotNone(r.describe_installation_problem(selected, [], "org/repo"))


class ExistingApps(unittest.TestCase):
    def good(self):
        """Return the inputs of an app and environment that match the judge's template."""
        expected = r.read_app_template("judge")
        return dict(
            expected=expected,
            installation={"permissions": dict(expected["default_permissions"]), "events": [],
                          "repository_selection": "selected"},
            visible_without_login=False,
            environment={"branches": ["main"], "default_branch": "main",
                         "variables": {"JUDGE_CLIENT_ID": "id"}, "secrets": ["JUDGE_PRIVATE_KEY"]},
            client_id="id", role="judge",
        )

    def test_a_matching_app_has_no_problems(self):
        """An app and environment as the pipeline needs them pass."""
        self.assertEqual(r.find_app_problems(**self.good()), [])

    def test_every_difference_is_reported(self):
        """Each kind of difference gives its own line."""
        changes = [
            ("visible_without_login", True),
            ("installation", None),
            ("installation", {"permissions": {"contents": "write"}, "events": [], "repository_selection": "selected"}),
            ("installation", {"permissions": r.read_app_template("judge")["default_permissions"], "events": ["push"],
                              "repository_selection": "selected"}),
            ("installation", {"permissions": r.read_app_template("judge")["default_permissions"], "events": [],
                              "repository_selection": "all"}),
            ("environment", None),
        ]
        for key, value in changes:
            self.assertEqual(len(r.find_app_problems(**{**self.good(), key: value})), 1, key)
        for key, value in (("branches", []), ("variables", {}), ("secrets", [])):
            inputs = self.good()
            inputs["environment"] = {**inputs["environment"], key: value}
            self.assertEqual(len(r.find_app_problems(**inputs)), 1, key)


class Tokens(unittest.TestCase):
    def test_the_jwt_is_signed_with_the_key(self):
        """A token made with a fresh key verifies with that key's public half."""
        with tempfile.TemporaryDirectory() as folder:
            key, public = f"{folder}/key.pem", f"{folder}/public.pem"
            subprocess.run(["openssl", "genrsa", "-out", key, "2048"], check=True, capture_output=True)
            subprocess.run(["openssl", "rsa", "-in", key, "-pubout", "-out", public], check=True, capture_output=True)
            header, claims, signature = r.build_jwt(123, key, 1000).split(".")

            def decode(part):
                """Return the bytes of one part of the token."""
                return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
            self.assertEqual(json.loads(decode(claims)), {"iat": 940, "exp": 1540, "iss": "123"})
            with open(f"{folder}/signature", "wb") as file:
                file.write(decode(signature))
            check = subprocess.run(["openssl", "dgst", "-sha256", "-verify", public, "-signature",
                                    f"{folder}/signature"], input=f"{header}.{claims}".encode(), capture_output=True)
            self.assertEqual(check.returncode, 0, check.stderr)

    def test_the_key_file_is_private_and_deleted(self):
        """The temporary key file is readable only by this user, and gone afterwards."""
        import os
        import stat
        with r.private_key_file("secret") as path:
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
