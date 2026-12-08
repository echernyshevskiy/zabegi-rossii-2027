import unittest

from pilot.superseded_drafts import bot_draft, included_patch, json_changes


class SupersededDraftChecks(unittest.TestCase):
    def test_only_complete_matching_changes_are_superseded(self):
        old = json_changes({'price': 4500}, {'price': 5000})
        expanded = json_changes({'price': 4500, 'other': 6500}, {'price': 5000, 'other': 7000})
        self.assertTrue(included_patch(old, expanded))
        self.assertTrue(included_patch(old, old))
        self.assertFalse(included_patch(expanded, old))
        self.assertFalse(included_patch(old, json_changes({'price': 4500}, {'price': 5500})))
        self.assertFalse(included_patch(old, json_changes({'price': 4000}, {'price': 5000})))
        self.assertFalse(included_patch({}, expanded))

    def test_course_identity_is_part_of_the_patch(self):
        a = {'slots': [{'id': 1, 'price': 4500}]}
        b = {'slots': [{'id': 1, 'price': 5000}]}
        other = {'slots': [{'id': 2, 'price': 5000}]}
        # Even a new course at the same position adds an ID edit to the old patch.
        self.assertFalse(included_patch(json_changes(a, other), json_changes(a, b)))
        self.assertFalse(included_patch(json_changes(a, b), json_changes(a, other)))

    def test_human_cross_repository_and_other_branches_are_preserved(self):
        pr = dict(state='OPEN', isDraft=True, isCrossRepository=False, baseRefName='main',
                  author={'is_bot': True, 'login': 'app/github-actions'}, headRefName='pilot/catalog-' + 'a'*64)
        self.assertTrue(bot_draft(pr))
        self.assertTrue(bot_draft(dict(pr, isDraft=False)))
        for changes in ({'state': 'CLOSED'}, {'isCrossRepository': True},
                        {'headRefName': 'feature/catalog'}, {'baseRefName': 'dev'},
                        {'author': {'is_bot': False, 'login': 'owner'}}):
            self.assertFalse(bot_draft(dict(pr, **changes)))

    def test_only_configured_app_and_legacy_bot_are_allowed(self):
        pr = dict(state='OPEN', isDraft=False, isCrossRepository=False, baseRefName='main',
                  author={'is_bot': True, 'login': 'app/catalog-bot'}, headRefName='pilot/catalog-' + 'a'*64)
        self.assertFalse(bot_draft(pr))
        self.assertTrue(bot_draft(pr, 'catalog-bot[bot]'))
        self.assertTrue(bot_draft(dict(pr, author={'is_bot': True, 'login': 'catalog-bot[bot]'}), 'catalog-bot[bot]'))
        self.assertFalse(bot_draft(dict(pr, author={'is_bot': True, 'login': 'app/other-bot'}), 'catalog-bot[bot]'))
        self.assertFalse(bot_draft(dict(pr, author={'is_bot': False, 'login': 'catalog-bot[bot]'}), 'catalog-bot[bot]'))
        with self.assertRaises(ValueError):
            bot_draft(pr, 'owner')
