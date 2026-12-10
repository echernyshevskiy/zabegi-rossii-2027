"""One reviewed organizer identity per team, while retaining joint organizers."""
import json
from pathlib import Path
import re
import unicodedata


def label(value):
    if not isinstance(value, str):
        raise ValueError('Organizer name must be a string')
    return ' '.join(unicodedata.normalize('NFKC', value).split())


def key(value):
    return label(value).casefold().replace('ё', 'е').translate(str.maketrans('–—−', '---')).translate(str.maketrans('', '', '«»“”"'))


class OrganizerRegistry:
    def __init__(self, data):
        if data.get('version') != 1 or not isinstance(data.get('organizers'), list):
            raise ValueError('Unsupported organizer registry')
        self.aliases, self.fallback = {}, {}
        ids = set()
        for row in data['organizers']:
            if not isinstance(row.get('id'), str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',row['id']) or row['id'] in ids:
                raise ValueError('Missing or repeated organizer ID')
            ids.add(row['id'])
            if not label(row['name']) or not isinstance(row.get('aliases'),list):
                raise ValueError('Organizer needs a canonical name and aliases')
            names = list(dict.fromkeys(label(n) for n in [row['name'], *row['aliases']]))
            if any(not n or re.search(r'\s+/\s+',n) for n in names):
                raise ValueError('Aliases must name one organizer, not a joint label')
            entry = dict(id='org:'+row['id'], name=label(row['name']), aliases=names)
            for name in names:
                normalized = key(name)
                if normalized in self.aliases and self.aliases[normalized]['id'] != entry['id']:
                    raise ValueError('An organizer alias belongs to two different teams: '+name)
                self.aliases[normalized] = entry

    @classmethod
    def load(cls, path=None):
        path = path or Path(__file__).with_name('organizers.json')
        return cls(json.loads(Path(path).read_text(encoding='utf-8')))

    def resolve(self, value):
        entries = {}
        for part in re.split(r'\s+/\s+',label(value)):
            if not part:
                continue
            normalized = key(part)
            entry = self.aliases.get(normalized)
            if entry is None:
                # Unknown teams remain distinct; no fuzzy matching or inference
                # from an overlapping word in a brand/legal name.
                entry = self.fallback.setdefault(normalized,dict(id='name:'+normalized,name=part,aliases=[part]))
            entries.setdefault(entry['id'],entry)
        return [dict(e,aliases=list(e['aliases'])) for e in entries.values()]

    def apply(self, record):
        original = record.get('org') or ''
        entries = self.resolve(original)
        record.update(orgOriginal=original, organizers=entries, org=' / '.join(e['name'] for e in entries),
                      orgAliases=list(dict.fromkeys([original,*[a for e in entries for a in e['aliases']]])))


def statistics(records):
    total = len(records)
    if len({r['id'] for r in records}) != total:
        raise ValueError('Statistics requires unique race IDs')
    teams, missing = {}, []
    for record in records:
        entries = record.get('organizers',[])
        if not entries:
            missing.append(dict(id=record['id'],name=record['name']))
        for entry in entries:
            team = teams.setdefault(entry['id'],dict(id=entry['id'],name=entry['name'],race_ids=set()))
            team['race_ids'].add(record['id'])
    rows = [dict(id=t['id'],name=t['name'],count=len(t['race_ids']),
                 share_percent=round(100*len(t['race_ids'])/total,3) if total else 0,
                 race_ids=sorted(t['race_ids'])) for t in teams.values()]
    rows.sort(key=lambda row:(-row['count'],key(row['name'])))
    return dict(version=1,total_races=total,total_organizers=len(rows),
                counting='Each race once per canonical organizer; joint organizers count separately.',
                organizers=rows,missing_organizer=missing)
