"""The repository checker accepts this repository and rejects each policy violation."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_repository import ROOT, check

CHECKOUT = "actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683"


def workflow(job_permissions="", uses=CHECKOUT, run="echo ok"):
    return f"""name: Example
on: {{push: {{}}}}
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-24.04
{job_permissions}    steps:
      - uses: {uses}
      - run: {run}
"""


class RepositoryChecksTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def errors_for(self, relative, content):
        self.write(relative, content)
        return check(self.root)

    def test_this_repository_passes(self):
        self.assertEqual([], check(ROOT))

    def test_valid_workflow_passes(self):
        self.assertEqual([], self.errors_for(".github/workflows/ci.yml", workflow()))

    def test_rejects_action_pinned_to_a_tag(self):
        errors = self.errors_for(".github/workflows/ci.yml", workflow(uses="actions/checkout@v4"))
        self.assertTrue(any("not pinned" in e for e in errors), errors)

    def test_rejects_oidc_token_outside_deploy_jobs(self):
        permissions = "    permissions: {contents: read, id-token: write}\n"
        errors = self.errors_for(".github/workflows/ci.yml", workflow(job_permissions=permissions))
        self.assertTrue(any("not approved" in e for e in errors), errors)

    def test_allows_oidc_token_for_deploy_job(self):
        content = workflow(job_permissions="    permissions: {contents: read, id-token: write}\n")
        content = content.replace("  build:", "  staging:")
        self.assertEqual([], self.errors_for(".github/workflows/deploy.yml", content))

    def test_rejects_write_permissions_by_default(self):
        content = workflow().replace("contents: read", "contents: write")
        errors = self.errors_for(".github/workflows/ci.yml", content)
        self.assertTrue(any("read-only" in e for e in errors), errors)

    def test_rejects_invalid_bash_without_running_it(self):
        marker = self.root / "executed"
        errors = self.errors_for(
            ".github/workflows/ci.yml", workflow(run=f"'touch {marker}; if then'")
        )
        self.assertTrue(any("not valid Bash" in e for e in errors), errors)
        self.assertFalse(marker.exists())

    def test_rejects_broken_local_markdown_link(self):
        errors = self.errors_for("README.md", "See [docs](docs/missing.md).\n")
        self.assertTrue(any("broken local link" in e for e in errors), errors)

    def test_rejects_secret_signatures(self):
        errors = self.errors_for("notes.md", "key AKIA" + "ABCDEFGHIJKLMNOP\n")
        self.assertTrue(any("access-key" in e for e in errors), errors)

    def test_rejects_trailing_whitespace(self):
        errors = self.errors_for("notes.md", "text   \n")
        self.assertTrue(any("whitespace" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
