import json
import re
import unittest
from pathlib import Path

ROOT = Path.cwd()
TEMPLATE = ROOT / "pipeline/setup/templates/ruleset-main.json"
SCRIPT = ROOT / "pipeline/setup/github-settings.sh"
CI = ROOT / ".github/workflows/ci.yml"


def load_template():
    return json.loads(TEMPLATE.read_text())


def checks():
    rules = [r for r in load_template()["rules"] if r["type"] == "required_status_checks"]
    assert len(rules) == 1, "expected exactly one required_status_checks rule"
    return rules[0]["parameters"]["required_status_checks"]


class RulesetMainContract(unittest.TestCase):
    def test_01_template_requires_policy_and_ci_ok(self):
        contexts = sorted(c["context"] for c in checks())
        self.assertEqual(contexts, ["ci-ok", "policy"])

    def test_02_ci_ok_is_tied_to_github_actions(self):
        by = {c["context"]: c for c in checks()}
        self.assertIn("ci-ok", by)
        self.assertIs(type(by["ci-ok"]["integration_id"]), int)
        self.assertEqual(by["ci-ok"]["integration_id"], 15368)

    def test_03_policy_is_left_for_the_judge_app(self):
        by = {c["context"]: c for c in checks()}
        self.assertIn("policy", by)
        self.assertNotEqual(by["policy"].get("integration_id"), 15368)
        self.assertIsInstance(by["policy"].get("integration_id"), str)

    def test_04_script_does_not_give_every_check_the_judge_id(self):
        text = SCRIPT.read_text()
        self.assertNotRegex(
            text,
            r"required_status_checks\[\]\.integration_id\)?\s*=",
            "script assigns the judge ID to every required check",
        )
        self.assertIn("judge_id", text)
        self.assertRegex(
            text,
            r"policy",
            "script must apply the judge ID to the policy check only",
        )
        # ci-ok must not be targeted by the judge ID assignment
        for line in text.splitlines():
            if "judge_id" in line or "$id" in line:
                self.assertNotIn("ci-ok", line.split("#")[0] if "=" in line and "ci-ok" in line and "$id" in line else "")

    def test_05_other_rules_and_settings_unchanged(self):
        t = load_template()
        self.assertEqual(t["name"], "main")
        self.assertEqual(t["target"], "branch")
        self.assertEqual(t["enforcement"], "active")
        self.assertEqual(
            t["bypass_actors"],
            [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}],
        )
        types = [r["type"] for r in t["rules"]]
        self.assertEqual(types, ["deletion", "non_fast_forward", "pull_request", "required_status_checks"])
        pr = t["rules"][2]["parameters"]
        self.assertEqual(pr["required_approving_review_count"], 1)
        self.assertTrue(pr["require_code_owner_review"])
        self.assertTrue(pr["dismiss_stale_reviews_on_push"])
        self.assertTrue(t["rules"][3]["parameters"]["strict_required_status_checks_policy"])
        # judge discovery unchanged
        text = SCRIPT.read_text()
        self.assertIn("environments/judge/variables/JUDGE_CLIENT_ID", text)
        self.assertIn('select(.client_id == \"$judge_client_id\") | .app_id', text)

    def test_06_ci_workflow_still_has_ci_ok_job(self):
        text = CI.read_text()
        self.assertRegex(text, re.compile(r"^  ci-ok:\s*$", re.M))


if __name__ == "__main__":
    unittest.main()
