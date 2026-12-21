"""Run from the repository root: python3 -m unittest discover pipeline/setup"""

import unittest

import register_apps as r


class Manifests(unittest.TestCase):
    def test_apps_are_private_without_webhook(self):
        """Both manifests ask for a private app with the webhook off and no events."""
        for role in ("judge", "writer"):
            manifest = r.build_manifest("org", "name", r.read_app_template(role), "http://x/done")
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
        manifest = r.build_manifest("org", "name", r.read_app_template("judge"), None)
        app = {"slug": "x", "permissions": dict(manifest["default_permissions"]), "events": []}
        r.check_app_matches_manifest(app, manifest)
        for change in ({"permissions": {**app["permissions"], "workflows": "write"}}, {"events": ["push"]}):
            with self.assertRaises(r.SetupError):
                r.check_app_matches_manifest({**app, **change}, manifest)

    def test_the_form_page_escapes_the_manifest(self):
        """The manifest sits in an HTML attribute, so its quotes are escaped."""
        manifest = r.build_manifest("org", 'a"b<c', r.read_app_template("judge"), None)
        page = r.build_form_page("org", manifest, "state")
        self.assertNotIn('a"b<c', page)
        self.assertIn("organizations/org/settings/apps/new?state=state", page)


class Names(unittest.TestCase):
    def test_the_slug_follows_githubs_rule(self):
        """Spaces and other characters become one dash; letters become lower case."""
        self.assertEqual(r.slug_from_name("more-magic judge"), "more-magic-judge")
        self.assertEqual(r.slug_from_name("More Magic  Writer!"), "more-magic-writer")
        for bad in ("", "---", "x" * 35):
            with self.assertRaises(r.SetupError):
                r.slug_from_name(bad)


class ExistingApps(unittest.TestCase):
    def good(self):
        """Return the inputs of an installed app that matches the judge's template."""
        expected = r.read_app_template("judge")
        return dict(
            expected=expected,
            installation={"permissions": dict(expected["default_permissions"]), "events": [],
                          "repository_selection": "selected"},
            visible_without_login=False,
        )

    def test_a_matching_app_has_no_problems(self):
        """An app as the pipeline needs it passes."""
        self.assertEqual(r.find_app_problems(**self.good()), [])

    def test_every_difference_is_reported(self):
        """Each kind of difference gives its own line."""
        good = self.good()["installation"]
        changes = [
            ("visible_without_login", True),
            ("installation", {**good, "permissions": {"contents": "write"}}),
            ("installation", {**good, "events": ["push"]}),
            ("installation", {**good, "repository_selection": "all"}),
        ]
        for key, value in changes:
            self.assertEqual(len(r.find_app_problems(**{**self.good(), key: value})), 1, key)


class FederationPolicies(unittest.TestCase):
    def policy(self, role):
        """Return the policy steps for an app of this role."""
        installation = {"app_slug": f"org-{role}", "html_url": "https://github.com/organizations/org/settings/installations/1"}
        return r.describe_federation_policy("org", "org/repo", "main", role, installation)

    def test_each_app_trusts_one_workflow_on_the_default_branch_for_one_event(self):
        """The judge trusts judge.yml on pull_request_target; the writer trusts open-pull-request.yml on workflow_dispatch."""
        judge, writer = self.policy("judge"), self.policy("writer")
        self.assertIn(".github/workflows/judge.yml", judge)
        self.assertIn("only pull_request_target", judge)
        self.assertIn(".github/workflows/open-pull-request.yml", writer)
        self.assertIn("only workflow_dispatch", writer)
        for text, role in ((judge, "judge"), (writer, "writer")):
            self.assertIn("Branch:          main", text)
            self.assertIn("Repository:      org/repo", text)
            self.assertIn(f"environment = {role}", text)
            self.assertIn(f"settings/apps/org-{role}", text)

    def test_the_trusted_workflows_exist_and_ask_for_an_oidc_token(self):
        """Each trusted workflow file exists, asks for id-token, and stores no private key."""
        root = r.TEMPLATES.parents[2]
        for role, trusted in r.TRUSTED_WORKFLOWS.items():
            text = (root / trusted["workflow"]).read_text(encoding="utf-8")
            self.assertIn("id-token: write", text, role)
            self.assertIn(f"name: {role}", text, role)
            self.assertIn(f"{trusted['event']}:", text, role)
            self.assertNotIn("private-key", text, role)


if __name__ == "__main__":
    unittest.main()
