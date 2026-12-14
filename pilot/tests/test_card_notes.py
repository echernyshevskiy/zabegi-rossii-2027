"""Keep public Russian catalogue notes short and free of structured fields."""

import csv
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SERVICE = re.compile(r'\b(?:уточня\w*|не опубликован\w*|в положении|в описании маршрута|'
                     r'детск\w*|подростков\w*|эстафет\w*|регистр\w*|стоимость|взнос|'
                     r'бесплатн\w*|асфальт\w*|брусчат\w*|набор высоты)\b', re.I)
STRUCTURED = re.compile(r'\b\d{1,2}:\d{2}\b|\b\d{1,2}[ .–-]+(?:'
                        r'января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\b|'
                        r'\b(?:от|до|с)\s+\d{1,2}\s+лет\b|\b\d+[,.]?\d*\s*(?:км|м)\b', re.I)


class CardNotesTests(unittest.TestCase):
    def test_russian_catalogue_notes(self):
        with (ROOT / 'work/races.txt').open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.reader(stream, delimiter='|', quoting=csv.QUOTE_NONE):
                if not row or row[0].startswith('#') or row[3].startswith('W-') or not row[12]:
                    continue
                with self.subTest(race=row[0]):
                    note = row[12]
                    self.assertEqual(note, ' '.join(note.split()))
                    self.assertLessEqual(len(note), 100)
                    self.assertNotRegex(note, SERVICE)
                    self.assertNotRegex(note, STRUCTURED)
                    normalized = lambda value: value.strip(' .!«»').casefold()
                    self.assertNotIn(normalized(note), {normalized(row[i]) for i in (8, 9, 10)})
