"""Carry confirmed missing date fragments between source checks."""

from pilot.abroad_additions import MISSING_DATE, PAGE_PROVIDERS
from pilot.auto_apply import moscow_day
from pilot.check_sources import normalize
from pilot.field_freshness import timestamp
from pilot.review_queue import safe_link, table_cell


def update(report, baselines, profiles, previous):
    abroad = {str(race['id']): name for name, race in baselines.items()
              if profiles.get(str(race['id']), {}).get('provider') in PAGE_PROVIDERS
              and profiles[str(race['id'])]['row'].split('|')[8] == name}  # номер мог занять другой старт
    active = {}
    for rid, prior in previous.items():
        profile = profiles.get(rid, {})
        if rid in abroad and prior['url'] == profile['url'] and prior['fragment'] == profile['date_fragment']:
            active[rid] = dict(prior, race=abroad[rid])
    if report.get('input') != 'live':
        return active

    for source in report['sources']:
        prefix, _, rid = source['source'].partition('-')
        if prefix != 'announcement' or rid not in abroad or source.get('reused'):
            continue
        profile = profiles[rid]
        if source.get('race') != abroad[rid] or source['url'] != profile['url']:
            continue
        checked_at = source['checked_at']
        prior = active.get(rid)
        if prior and timestamp(checked_at) <= timestamp(prior['checked_at']):
            continue
        fragment = profile['date_fragment']
        if source.get('error_phase') == 'parse' and source.get('error') == normalize(MISSING_DATE + fragment)[:240]:
            active[rid] = dict(race=abroad[rid], url=profile['url'], fragment=fragment, checked_at=checked_at,
                               since=prior['since'] if prior else moscow_day(checked_at).isoformat())
        elif 'error' not in source and any(f['field'] == 'date_range' and f['decision'] != 'review'
                                          and f['evidence'] == normalize(fragment)[:180] for f in source.get('fields', [])):
            active.pop(rid, None)
    return active


def render(alerts):
    if not alerts:
        return []
    lines = ['## Зарубежные старты', '',
             'Сверенный фрагмент даты пропал. Владельцу нужно перепроверить карточку.', '',
             '| № | Старт | Официальная страница | Пропавший фрагмент | Не найден с |',
             '| --- | --- | --- | --- | --- |']
    for rid, alert in sorted(alerts.items(), key=lambda item: int(item[0])):
        race = table_cell(alert['race']).replace('@', '@\u200b')
        fragment = table_cell(alert['fragment']).replace('@', '@\u200b')
        lines.append(f"| {rid} | {race} | [Источник]({safe_link(alert['url'])}) | {fragment} | {alert['since']} |")
    return [*lines, '']
