from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from security.check_action_pins import check


class ActionPins(TestCase):
    def test_quoted_and_multiline_floating_refs_are_rejected(self):
        for reference in ('"actions/checkout@v7"', '>\n          actions/checkout@v7'):
            with self.subTest(reference=reference), TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'test.yml').write_text('jobs:\n  build:\n    steps:\n      - uses: ' + reference + '\n')
                with self.assertRaises(SystemExit):
                    check(root)

    def test_pinned_and_local_workflows_are_allowed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.yml').write_text('jobs:\n  build:\n    uses: ./.github/workflows/local.yml\n'
                '  second:\n    steps:\n      - uses: actions/checkout@' + 'a' * 40 + '\n')
            check(root)
