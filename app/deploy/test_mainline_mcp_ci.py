"""The actual main CI must run the reviewed integration suites at one SHA."""
import importlib.util
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]


class MainlineMcpCITests(unittest.TestCase):
    def test_all_required_suites_are_unconditional_local_reusable_jobs(self):
        contract = json.loads((ROOT/'app/deploy/mainline-mcp-ci-contract.json').read_text())
        ci = (ROOT/'.github/workflows/ci.yml').read_text()
        headers = list(re.finditer(r'(?m)^  ([a-zA-Z0-9_-]+):\s*$', ci))
        bodies = {m.group(1): ci[m.end():headers[i+1].start() if i+1 < len(headers) else len(ci)]
                  for i, m in enumerate(headers)}
        for job, filename in contract['required_reusable_jobs'].items():
            with self.subTest(job=job):
                self.assertIn(job, bodies)
                lines = [x.strip() for x in bodies[job].splitlines() if x.strip() and not x.lstrip().startswith('#')]
                # No paths/if/continue-on-error/secrets: inherit can turn a suite optional.
                expected = [f'uses: ./.github/workflows/{filename}', 'permissions:', 'contents: read']
                # Only the OCI rehearsal may read Actions artifacts; no write scopes.
                if job == 'mcp-integrated-runtime-oci':
                    expected.append('actions: read')
                self.assertEqual(lines, expected)
                workflow = (ROOT/'.github/workflows'/filename).read_text()
                self.assertIn('\non:\n  workflow_call:\n', workflow)
                self.assertNotIn('secrets: inherit', workflow)
                self.assertNotRegex(workflow, r'(?m)^\s*environment:')
        for job in contract['required_local_jobs']:
            self.assertIn(job, bodies)
            self.assertNotRegex(bodies[job], r'(?m)^    if:')

    def test_oci_artifact_read_permission_is_narrow_and_review_only(self):
        ci = (ROOT/'.github/workflows/ci.yml').read_text()
        workflow = (ROOT/'.github/workflows/mcp-reviewed-oci-images.yml').read_text()
        self.assertEqual(len(re.findall(r'(?m)^\\s+actions: read
        config = (ROOT/'app/backend/src/main/resources/application.yml').read_text()
        for setting in ('MATRIX_PRP_MCP_ENABLED', 'MATRIX_PRP_MCP_OAUTH_ENABLED',
                        'MATRIX_PRP_MCP_WRITE_ENABLED'):
            self.assertIn('${' + setting + ':false}', config)
        workflow = (ROOT/'.github/workflows/deploy-prp.yml').read_text()
        self.assertIn("needs.release_control.outputs.publish_allowed == 'true'", workflow)
        self.assertIn('environment:\n      name: production', workflow)


if __name__ == '__main__': unittest.main()
, ci)), 1)
        self.assertRegex(workflow, r'(?m)^permissions:\\n  contents: read\\n  actions: read\\n
        config = (ROOT/'app/backend/src/main/resources/application.yml').read_text()
        for setting in ('MATRIX_PRP_MCP_ENABLED', 'MATRIX_PRP_MCP_OAUTH_ENABLED',
                        'MATRIX_PRP_MCP_WRITE_ENABLED'):
            self.assertIn('${' + setting + ':false}', config)
        workflow = (ROOT/'.github/workflows/deploy-prp.yml').read_text()
        self.assertIn("needs.release_control.outputs.publish_allowed == 'true'", workflow)
        self.assertIn('environment:\n      name: production', workflow)


if __name__ == '__main__': unittest.main()
)
        self.assertNotRegex(workflow, r'(?m)^\\s*(?:actions|contents|packages|id-token): write
        config = (ROOT/'app/backend/src/main/resources/application.yml').read_text()
        for setting in ('MATRIX_PRP_MCP_ENABLED', 'MATRIX_PRP_MCP_OAUTH_ENABLED',
                        'MATRIX_PRP_MCP_WRITE_ENABLED'):
            self.assertIn('${' + setting + ':false}', config)
        workflow = (ROOT/'.github/workflows/deploy-prp.yml').read_text()
        self.assertIn("needs.release_control.outputs.publish_allowed == 'true'", workflow)
        self.assertIn('environment:\n      name: production', workflow)


if __name__ == '__main__': unittest.main()
)
        start = workflow.index('      - name: Fetch the pinned previous V31 CI-only archive')
        end = workflow.index('      - name:', start + 8)
        step = workflow[start:end]
        for required in ("github.event_name == 'pull_request'",
                         "github.event.pull_request.number == 501",
                         "github.event.pull_request.head.repo.full_name == github.repository",
                         "github.head_ref == 'feat/personal-os-v31-main-promotion-20261127'",
                         'actions/artifacts/16626269172/zip',
                         'a2f1acc00d18ea20bc5d9893c9f6509b1fbe0f8383d636bcca5dddce500de90f',
                         'sha256sum --check --status'):
            self.assertIn(required, step)
        self.assertEqual(workflow.count('GH_TOKEN:'), 1)
        self.assertIn('GH_TOKEN: ${{ github.token }}', step)
        self.assertNotIn('github.token', workflow[:start] + workflow[end:])

    def test_release_retains_production_gate_and_disabled_mcp_defaults(self):
        config = (ROOT/'app/backend/src/main/resources/application.yml').read_text()
        for setting in ('MATRIX_PRP_MCP_ENABLED', 'MATRIX_PRP_MCP_OAUTH_ENABLED',
                        'MATRIX_PRP_MCP_WRITE_ENABLED'):
            self.assertIn('${' + setting + ':false}', config)
        workflow = (ROOT/'.github/workflows/deploy-prp.yml').read_text()
        self.assertIn("needs.release_control.outputs.publish_allowed == 'true'", workflow)
        self.assertIn('environment:\n      name: production', workflow)


if __name__ == '__main__': unittest.main()
