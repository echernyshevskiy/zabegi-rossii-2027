"""Read-only confirmations from reviewed foreign pages. Never emit autopilot fields."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re
from urllib.parse import urlsplit

from pilot import price_steps
from pilot.review_queue import fingerprint

FEE = 'entry_fee'
INCLUDED = 'package_included'
REG = 'registration'


def official(url):
    from pilot.autopilot import AGGREGATOR_HOSTS
    host = (urlsplit(url).hostname or '').removeprefix('www.')
    return host and host not in AGGREGATOR_HOSTS | {'42cal.com', 'aims-worldrunning.org'}


def validate(profile):
    rules = profile['commerce']
    if profile['provider'] != 'reviewed_abroad' or not isinstance(rules, list) or not rules:
        raise ValueError('commerce: нужен зарубежный профиль и непустой список правил')
    detail = profile['detail']
    slots = {s['id']: s for s in detail['slots'] if s.get('audience') != 'kids'}
    pages = {p['url']: p['fragments'] for p in profile['pages']}
    seen = set()
    for rule in rules:
        kind, sid = rule['field'], rule.get('slot_id')
        common = {'field', 'channel', 'url', 'fragment', 'requires', 'from', 'until', 'exclude'}
        keys = {REG: {'state'}, FEE: {'slot_id', 'price', 'currency', 'parts', 'symbol'}, INCLUDED: {'slot_id'}}
        if kind not in keys or set(rule) - common - keys[kind] or sid in seen:
            raise ValueError('commerce: неверное или повторное поле')
        seen.add(sid)
        if rule['channel'] not in ('direct', 'ballot', 'qualification', 'tour'):
            raise ValueError('commerce: неизвестный способ участия')
        for item in [rule, *rule.get('requires', [])]:
            if (not official(item['url']) or item['fragment'] not in pages.get(item['url'], ())
                    or item['fragment'] == profile['date_fragment']):
                raise ValueError('commerce: нужна отдельная строка из pages')
        if not isinstance(rule.get('exclude', []), list) or not all(
                isinstance(s, str) and s.strip() for s in rule.get('exclude', [])):
            raise ValueError('commerce: неверная строка исключения')
        for key in ('from', 'until'):
            if key in rule and datetime.strptime(rule[key], price_steps.STAMP).strftime(price_steps.STAMP) != rule[key]:
                raise ValueError('commerce: неверное местное время')
        if rule.get('from', '') > rule.get('until', '9999'):
            raise ValueError('commerce: обратный интервал')
        if kind == REG:
            if rule['state'] not in ('open', 'closed', 'planned', 'soldout') or detail.get('state') != rule['state']:
                raise ValueError('commerce: статус не совпадает с профилем')
            continue
        if type(sid) is not int or sid not in slots:
            raise ValueError('commerce: нужна взрослая дистанция')
        if kind == INCLUDED:
            if rule['channel'] != 'tour' or slots[sid].get('price') is not None:
                raise ValueError('commerce: включённый взнос нельзя считать числовой ценой')
            continue
        currency, price = rule['currency'], rule['price']
        parts = rule.get('parts', [price])
        symbol = rule.get('symbol', currency)
        symbols = {'GBP': '£', 'EUR': '€', 'JPY': '¥', 'TRY': '₺', 'ISK': 'kr'}
        if (currency != detail.get('currency') or not re.fullmatch('[A-Z]{3}', currency)
                or symbol not in (currency, symbols.get(currency)) or not symbol or symbol not in rule['fragment']
                or type(price) is not int or price <= 0 or price != slots[sid].get('price')
                or not parts or not all(type(v) is int and v > 0 for v in parts) or sum(parts) != price):
            raise ValueError('commerce: нужна цена профиля в валюте организатора')
        for step in price_steps.steps(profile):
            if step['slot_id'] == sid and (not official(step['url']) or not all(
                    symbol in variant for variant in price_steps.variants(step))):
                raise ValueError('commerce: нужна валюта и официальная страница каждой ступени')
        # Repeated compulsory charges must occur separately in the reviewed line.
        plain = re.sub(r"(?<=\d)[ \u00a0\u202f,.'](?=\d{3}(?!\d))", '', rule['fragment'])
        if any(len(re.findall(rf'(?<![\d.,]){v}(?!\d|[.,](?!00\b)\d)', plain)) < parts.count(v) for v in parts):
            raise ValueError('commerce: сумма или обязательные сборы отсутствуют в строке')


def current(profile, now):
    """Use the same local minute and the same step as the trusted price updater."""
    stamp = price_steps.local_stamp(profile, now)
    steps = price_steps.active(profile, now)
    slots = {s['id']: s for s in profile['detail']['slots']}
    for base in profile['commerce']:
        rule = base
        if base['field'] == FEE:
            sid = base['slot_id']
            if step := steps.get(sid):
                rule = {k: v for k, v in base.items() if k not in ('from', 'until', 'parts')}
                rule.update(step)
            elif (slots[sid].get('priceUntil', '9999') < stamp[:10] or any(
                    s['slot_id'] == sid and s['from'] <= stamp for s in price_steps.steps(profile))):
                continue
        if rule.get('from', '') <= stamp <= rule.get('until', '9999'):
            yield rule


def token(profile, rule):
    return fingerprint([profile['row'], profile['date_fragment'], rule])


def page_checks(profile, url, now):
    """Require positive evidence on a single response, never a union across retries."""
    checks = []
    for rule in current(profile, now):
        items = [i for i in [rule, *rule.get('requires', [])] if i['url'] == url]
        if items:
            checks.append((token(profile, rule), items, rule.get('exclude', [])))
    return checks


def matched(checks, text):
    def present(item):
        # A price ending in 120 must not match 1200 or 120.50.
        for line in price_steps.variants(item):
            if line not in text:
                continue
            left = r'(?<!\d)' if line[0].isdigit() else ''
            right = r'(?!\d|[.,]\d)' if line[-1].isdigit() else ''
            if re.search(left + re.escape(line) + right, text):
                return True
        return False

    return {key: 'blocked' if any(s in text for s in exclude) else 'confirmed'
            for key, items, exclude in checks
            if any(s in text for s in exclude) or all(present(item) for item in items)}


def configured(profile, field):
    """URLs providing evidence, including the page establishing the season."""
    kind = {'prices': FEE, 'registration': REG}.get(field)
    rules = [r for r in profile.get('commerce', []) if r['field'] == kind]
    if not rules:
        return set()
    urls = {profile['url']}
    for rule in rules:
        urls.update(i['url'] for i in [rule, *rule.get('requires', [])])
        if kind == FEE:
            urls.update(s['url'] for s in price_steps.steps(profile) if s['slot_id'] == rule['slot_id'])
    return urls


def observations(report, baselines, profiles, now=None):
    """One result per configured fact. Missing pages never borrow a previous run."""
    from pilot.field_freshness import timestamp
    now = now or datetime.now(timezone.utc)
    sources = defaultdict(list)
    if report.get('input') == 'live':
        for source in report.get('sources', []):
            sources[source['source']].append(source)
    for name, race in baselines.items():
        rid = str(race['id'])
        p = profiles.get(rid, {})
        if not p.get('commerce') or p.get('provider') != 'reviewed_abroad':
            continue
        row = p['row'].split('|')
        if (row[0] != rid or row[8] != name or row[3] != race.get('region')
                or p['detail']['utcOffset'] != race.get('utc_offset')):
            continue
        pages = list(dict.fromkeys([*(x['url'] for x in p['pages']), *price_steps.urls(p)]))
        keys = {url: f'card-{rid}-{i}' if i > 1 else 'announcement-' + rid for i, url in enumerate(pages, 1)}
        slots = {s['id']: s for s in race['slots'] if s.get('audience') != 'kids'}
        reviewed = {s['id']: s for s in p['detail']['slots']}
        day = price_steps.local_stamp(p, now)[:10]
        for rule in current(p, now):
            kind, sid = rule['field'], rule.get('slot_id')
            key = token(p, rule)
            slot = slots.get(sid, {})
            if sid is not None and (not slot or slot.get('km') != reviewed[sid].get('km')):
                continue
            if kind == REG:
                value, expected = rule['state'], race.get('state')
            elif kind == FEE:
                value = dict(amount=rule['price'], currency=rule['currency'])
                expected = dict(amount=slot.get('price'), currency=race.get('currency'))
                if (slot.get('priceUntil') or '9999') < day:
                    expected = None
            else:
                value, expected = True, bool(slot and slot.get('price') is None)
            required = {i['url'] for i in [rule, *rule.get('requires', [])]}
            stamps, errors = [], []
            attempted, blocked = True, False
            for url in dict.fromkeys([p['url'], *sorted(required)]):
                reads = sources[keys[url]]
                result = reads[0] if len(reads) == 1 else {}
                at = timestamp(result['checked_at']) if result.get('checked_at') else None
                if not at or result.get('reused') or not timedelta() <= now - at <= timedelta(hours=24):
                    attempted = False
                evidence = result.get('card', {}).get('commerce', {})
                marker = evidence.get(key) if isinstance(evidence, dict) else None
                if (not attempted
                        or result.get('race') != name or result.get('url') != url
                        or result.get('status') != 'observed'
                        or any(result.get(k) for k in ('error', 'primary_error', 'evening_error'))
                        or (url == p['url'] and not any(
                            f.get('field') == 'date_range' and f.get('decision') == 'unchanged'
                            and f.get('observed') == race['dates'] and f.get('evidence') == p['date_fragment']
                            for f in result.get('fields', [])))
                ):
                    errors.append(url)
                elif url in required and marker != 'confirmed':
                    blocked |= marker == 'blocked'
                    errors.append(url)
                else:
                    stamps.append(at)
            yield dict(name=name, race_id=race['id'], field=kind, slot_id=sid, channel=rule['channel'],
                       source=keys[rule['url']], url=rule['url'], value=value,
                       checked_at=min(stamps).isoformat() if not errors else None,
                       matches=value == expected, errors=errors, attempted=attempted,
                       binding=fingerprint([key, blocked, race['dates'], sorted(slots) if kind == FEE else None,
                                            expected, race['utc_offset']]))


def ledger(items):
    for item in items:
        if not item['checked_at']:
            continue
        sid, kind = item['slot_id'], item['field']
        subject = 'event' if sid is None else f'course-{sid}'
        observation = dict(value=item['value'], at=item['checked_at'])
        yield dict(target=f"{item['race_id']}:{kind}:{subject}", race_id=item['race_id'],
                   field=kind, subject=subject, source=item['source'], url=item['url'], rank=3,
                   channel=item['channel'], commerce_proof=item['binding'], slot_id=sid,
                   last_observed=observation, last_confirmed=observation if item['matches'] else None)


def price_evidence(race, slot, facts):
    from pilot.field_freshness import comparable
    rows = [f for f in facts if type(f.get('slot_id')) is int and f['slot_id'] == slot['id']]
    expected = comparable('price_rub', slot.get('price'))
    if any(f['field'] == FEE for f in rows):
        return (dict(amount=expected, currency=race.get('currency')) if expected is not None else None,
                [f for f in rows if f['field'] == FEE])
    if race.get('currency') and race['currency'] != 'RUB':
        return expected, []
    return expected, [f for f in rows if f['field'] == 'price_rub']


def apply_tier(items, state, tiers, now, prices, statuses, failures):
    """Carry a timestamp through an outage only for the same tariff and catalogue."""
    active, bindings = set(), defaultdict(lambda: defaultdict(list))
    for item in items:
        rid, name, kind = item['race_id'], item['name'], item['field']
        if rid not in tiers:
            continue
        identity = f"commerce-{rid}-{kind}-{item['slot_id']}|{item['url']}"
        active.add(identity)
        log = state['sources'].setdefault(identity, dict(race=name, race_id=rid, url=item['url']))
        if kind != INCLUDED:
            stamp = 'prices_checked_at' if kind == FEE else 'registration_checked_at'
            bindings[str(rid)][stamp].append(item['binding'])
        if not item['attempted']:
            continue
        if item['errors']:
            log.setdefault('failure_since', now.isoformat())
            log.update(last_attempt=now.isoformat(), url=item['errors'][0],
                       error='Не подтверждена строка зарубежного профиля')
            failures[name].add('price_rub' if kind == FEE else kind)
        else:
            log.update(last_attempt=now.isoformat(), last_success=item['checked_at'], url=item['url'])
            log.pop('failure_since', None)
            log.pop('error', None)
        if kind == INCLUDED:
            continue
        if not item['matches'] or not item['checked_at']:
            continue
        at = datetime.fromisoformat(item['checked_at'])
        if kind == FEE:
            prices.setdefault(name, {})[item['slot_id']] = at
        else:
            statuses[name] = at
    for rid, entry in state['races'].items():
        if rid not in bindings and 'commerce' not in entry:
            continue
        current_keys = {k: fingerprint(sorted(v)) for k, v in bindings[rid].items()}
        previous = entry.pop('commerce', {})
        for key in previous.keys() | current_keys.keys():
            if previous.get(key) != current_keys.get(key):
                entry.pop(key, None)
        if current_keys:
            entry['commerce'] = current_keys
    return active
