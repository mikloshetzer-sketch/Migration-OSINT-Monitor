import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from analysis.narrative_taxonomy_preview import RULES, classify, preview


class TaxonomyTests(unittest.TestCase):
    def test_examples(self):
        cases = {
            'policy_regulation': 'The parliament has opened a broad public debate on immigration reform.',
            'asylum_protection': 'El parlamento debate el derecho de asilo y la reforma administrativa.',
            'border_policy': 'La politique de contrôle des frontières pour les migrants est débattue au parlement.',
            'deportation_return': 'Парламент обсуждает массовую депортацию мигрантов и правовые вопросы.',
            'trafficking_discourse': 'يناقش البرلمان قانون مكافحة الاتجار بالبشر وحقوق الضحايا في المجتمع.',
            'humanitarian': 'A menekültek számára nyújtott humanitárius segítség fontos közpolitikai kérdés.',
            'economic_effects': 'The economic impact of immigration is discussed by researchers in a new public study.',
            'social_integration': 'L’intégration des réfugiés suscite un débat public au sein du parlement.',
            'geopolitics': 'El gobierno debate los acuerdos migratorios y la cooperación internacional.',
            'media_discourse': 'Общественная дискуссия о том, как дезинформация о мигрантах влияет на общество.',
        }
        self.assertEqual(len(RULES), 10)
        for key, value in cases.items():
            with self.subTest(key=key):
                self.assertEqual(classify(value), key)

    def test_abstain(self):
        self.assertEqual(classify('Migration news'), 'short_or_empty')
        self.assertEqual(classify('Public discussion on humanitarian aid following the earthquake in the country.'), 'no_migration_context')
        self.assertEqual(classify('Immigration policy and refugee protection were discussed in parliament.'), 'ambiguous')
        self.assertEqual(classify('Migrants were mentioned in an article, without further policy discussion.'), 'no_specific_rule')
        self.assertNotEqual(classify('A discussion of election results at https://example.com/immigration-policy in parliament.'), 'policy_regulation')

    def test_database_readonly_aggregate(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'data.db'
            db = sqlite3.connect(p)
            db.execute('CREATE TABLE collected_posts(source,text,is_noise,is_operational,author)')
            sample = ('x', 'The parliament has opened a debate on immigration policy.', 0, 0, 'private-test-author')
            db.executemany('INSERT INTO collected_posts VALUES(?,?,?,?,?)', [sample]*6 + [
                ('telegram', 'The debate on immigration policy took place at parliament.', 0, 1, 'secret'),
                ('x', 'The debate on immigration policy took place at parliament.', 1, 0, 'secret'),
                ('reddit', 'An article about migrants without specific policy context.', 0, 0, 'secret'),
            ])
            db.commit()
            db.close()
            before = hashlib.sha256(p.read_bytes()).digest()
            result = preview(p)
            self.assertEqual(hashlib.sha256(p.read_bytes()).digest(), before)
            self.assertEqual(result['source_records'], 9)
            self.assertEqual(result['scope_records'], 7)
            self.assertEqual(result['classified'], 6)
            self.assertEqual(result['unclassified_in_scope'], 1)
            self.assertEqual(result['categories'][0]['records'], 6)
            self.assertNotIn('private-test-author', json.dumps(result))
            self.assertNotIn(sample[1], json.dumps(result))
            self.assertFalse(result['database_writes'])


if __name__ == '__main__':
    unittest.main()
