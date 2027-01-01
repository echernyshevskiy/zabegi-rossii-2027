"""Prepare a reviewable change to the published snapshot from pilot evidence."""

import argparse
import hashlib
import json
import os
from copy import deepcopy
from collections import defaultdict
from datetime import date, datetime
from math import isfinite
from pathlib import Path

from pilot.catalog_patch import propose_approved
from pilot.check_sources import MOSCOW, ROOT, SOURCE_REGISTRY, configured_sources, load_baselines, price_change_needs_review
from pilot.field_freshness import render_freshness, update_freshness
from pilot.review_queue import FIELD_NAMES, render_queue, safe_link, table_cell, update_queue
from pilot.quality_history import render_history, update_history
from pilot.field_coverage import build_coverage, render_coverage
from pilot.course_inventory import update_inventory, render_inventory


def price_observations(report, baselines):
    price_sources = {source.key: source for source in configured_sources(baselines) if 'price_rub' in source.checks}
    grouped = defaultdict(list)
    for result in report['sources']:
        source = price_sources.get(result['source'])
        if source is None or 'error' in result or result['race'] != source.race or result['url'] != source.url:
            continue
        from pilot.course_identity import bind_result
        result=bind_result(result,baselines[result['race']])
        fields = result.get('fields', [])
        dates = [field for field in fields if field['field'] == 'date_range']
        verified_tariff = source.key.startswith('tariffs-') and 'tariff_rub' in source.checks
        if not verified_tariff and (len(dates) != 1 or dates[0]['decision'] != 'unchanged'):
            continue
        if source.key.startswith('myrace-') and not any(
            field['field'] == 'registration_signal' and field['observed'] == 'checkout_link' for field in fields
        ):
            continue
        for field in fields:
            km = field.get('slot_km')
            if field['field'] != 'price_rub' or type(km) not in (int, float) or not isfinite(km) or km <= 0:
                continue
            day = report.get('day') or datetime.fromisoformat(result['checked_at']).astimezone(MOSCOW).date().isoformat()
            if verified_tariff and not field.get('tariff_verified'):
                continue
            if (field.get('valid_through') and day > field['valid_through']) or (
                    field.get('valid_from') and day < field['valid_from']):
                continue
            from pilot.course_identity import field_slot
            slot=field_slot(field,baselines[source.race])
            if slot is not None:grouped[(source.race,slot['id'])].append((result,field))
    for key, observations in grouped.items():
        periods = [(result, field) for result, field in observations if field.get('tariff_verified')]
        if periods and len({field['observed'] for _, field in observations}) == 1:
            # Matching platform and tariff are two proofs of one current price.
            bounds = {(field.get('valid_from'), field['valid_through']) for _, field in periods}
            if len(bounds) == 1:
                grouped[key] = [periods[0]]
    return grouped


def tariff_allows_price(report, race, sid, price, baselines):
    race_id = str(baselines[race]['id'])
    url = SOURCE_REGISTRY.get('tariff_sources', {}).get(race_id)
    if not url:
        return True
    sources = [result for result in report['sources'] if result['source'] == f'tariffs-{race_id}'
               and result['race'] == race and result['url'] == url and 'error' not in result]
    if len(sources) != 1:
        return False
    day = report.get('day') or datetime.fromisoformat(sources[0]['checked_at']).astimezone(MOSCOW).date().isoformat()
    prices = [field for field in sources[0].get('fields', ()) if field['field'] == 'tariff_rub'
              and field.get('slot_id') == sid and field['decision'] == 'observed_only']
    return (len(prices) == 1 and prices[0]['observed'] == price
            and (prices[0].get('valid_from') is None or prices[0]['valid_from'] <= day)
            and day <= prices[0].get('valid_through', ''))


def propose_prices(report, details, *, queue=None, baselines=None, approved_only=False, exclude=()):
    proposed = []
    baselines = load_baselines() if baselines is None else baselines
    for (race, sid), observations in sorted(price_observations(report, baselines).items()):
        item = {}
        if queue is not None and baselines is not None:
            item = queue['entries'].get(f"{baselines[race]['id']}:price_rub:course-{sid}", {})
            if item.get('status') == 'dismissed':
                continue
        slots = [slot for slot in details.get(race, {}).get('slots', []) if slot['id'] == sid]
        if len(slots) != 1 or len(observations) != 1:
            continue
        if ((approved_only and item.get('status') != 'approved')
                or (race, 'price_rub', slots[0].get('id')) in exclude):
            continue
        result, field = observations[0]
        if field.get('tariff_verified') and (item.get('status') != 'approved'
                or slots[0].get('id') != field.get('slot_id')):
            continue
        old, new = field['baseline'], field['observed']
        first_price = (old is None and field['decision'] == 'observed_only'
                       and item.get('status') == 'approved' and item.get('proposed') == new)
        if ((not first_price and (field['decision'] != 'candidate' or type(old) is not int or old < 0))
                or type(new) is not int or new <= 0 or old == new or slots[0].get('price') != old
                or price_change_needs_review(old, new)
                or not tariff_allows_price(report, race, sid, new, baselines)):
            continue
        slots[0]['price'] = new
        if field.get('tariff_verified'):
            slots[0].update(priceUntil=field['valid_through'], priceSource=result['url'])
        else:
            # An unbounded new price cannot inherit a previous tariff's end date.
            slots[0].pop('priceUntil', None)
            slots[0].pop('priceSource', None)
        proposed.append({'race': race, 'slot_id':sid, 'km': slots[0]['km'], 'old': old, 'new': new,
                         'source': result['source'], 'url': result['url'], 'checked_at': result['checked_at'],
                         **({'price_until': field['valid_through']} if field.get('tariff_verified') else {})})
    return proposed


def draft_id(proposed):
    changes = [[item['race'], item.get('slot_id',item.get('id', item.get('km'))), item['old'], item['new']] for item in proposed]
    for change, item in zip(changes, proposed):
        if item.get('price_until'):
            change.append(item['price_until'])
    ordered = sorted(changes) if all('km' in item for item in proposed) else sorted(changes, key=lambda item: (item[0], str(item[1])))
    content = json.dumps(ordered, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def render_draft_body(proposed,run_url,queue):
    lines=[f'Предлагает {len(proposed)} подтверждённых изменений календаря. Источники сверены сборщиком; слияние остаётся отдельным действием.',
           '', '| Забег | Поле | Было | Стало | Источник |', '|---|---|---|---|---|']
    shown=0
    for item in proposed:
        label=f"{item['km']} км · цена" if 'km' in item else ' · '.join(filter(None,(FIELD_NAMES[item['field']],item.get('subject'))))
        value=f"{item['new']} (по {item['price_until']})" if item.get('price_until') else item['new']
        row=f"| {table_cell(item['race'])} | {table_cell(label)} | {table_cell(item['old'])} | {table_cell(value)} | [Источник]({safe_link(item['url'])}) |"
        if sum(len(s)+1 for s in lines)+len(row)>45000:
            break
        lines.append(row);shown+=1
    if shown<len(proposed):
        lines.extend(['',f'В таблице показано {shown} из {len(proposed)} изменений; полный список — в отчёте прогона.'])
    pending=sum(e['status']=='pending' for e in queue['entries'].values())
    base=run_url.partition('/actions/runs/')[0] if '/actions/runs/' in run_url else ''
    lines.extend(['',f'В очереди остаётся вопросов: {pending}. Они не включены в этот PR автоматически.',
                  '', 'Что проверить владельцу: изменения в таблице и ссылки на источники; '
                  'перед слиянием дождитесь четырёх зелёных проверок. Слияние выполняет владелец.'])
    if safe_link(run_url):lines.extend(['',f'[Прогон и полные доказательства]({safe_link(run_url)})'])
    if safe_link(base):
        lines.extend(['',f'[Очередь]({base}/blob/pilot/review-state/README.md) · '
                      f'[Состав дистанций]({base}/blob/pilot/review-state/course-inventory.md) · '
                      f'[Покрытие]({base}/blob/pilot/review-state/coverage.md)'])
    return '\n'.join(lines)+'\n'


def render_summary(report, proposed, run_url='', *, queue=None, blocked=()):
    if queue is None:
        queue, _ = update_queue(report, load_baselines(), {}, {})
    summary = ['## Сравнение с опубликованным календарём', '']
    statuses = {'complete': 'Сверка источников завершена', 'partial': 'Сверка частичная',
                'failed': 'Все источники недоступны', 'skipped': 'Резервный прогон пропущен'}
    if status := statuses.get(report.get('status')):
        summary.extend([f'**{status}.**', ''])
    if report.get('recovery') == 'selective':
        summary.extend([
            f"Вечером повторно проверено источников — **{len(report['attempted_sources'])}**. "
            f"Из утренней сверки сохранено результатов — **{len(report['reused_sources'])}**.", '',
        ])
    if coverage := report.get('coverage'):
        checks = coverage['check_status']
        summary.extend([
            f"Прямая проверка охватывает **{coverage['monitored_races']} из {coverage['catalog_races']}** стартов.",
            f"Данные получены в **{checks.get('observed', 0)} из {sum(checks.values())}** проверок полей.", '',
        ])
        if registration := coverage.get('registration_checks'):
            summary.extend([
                '### Статус регистрации', '',
                '| Явный статус | Только сигнал | Требует проверки | Нет данных | Ошибка источника |',
                '|---:|---:|---:|---:|---:|',
                '| ' + ' | '.join(str(registration.get(key, 0))
                                   for key in ('observed', 'signal', 'review', 'missing', 'error')) + ' |', '',
                'Ссылка на оформление, видимый остаток слотов и анонс без даты учитываются как сигналы.', '',
            ])
    if run_url:
        summary.extend([f'[Прогон с источниками и отчётом]({run_url})', ''])
    summary.extend(['### Правки в черновике', ''])
    if proposed:
        summary.extend(['| Забег | Поле | Было | Стало | Источник |', '|---|---|---|---|---|'])
        for item in proposed:
            label = f"{item['km']} км" if 'km' in item else f"{FIELD_NAMES[item['field']]} · {item['subject']}"
            summary.append(f"| {table_cell(item['race'])} | {table_cell(label)} | {table_cell(item['old'])} "
                           f"| {table_cell(item['new'])} | [Источник]({safe_link(item['url'])}) |")
    else:
        summary.append('Подтверждённых изменений для черновика нет.')
    baselines = load_baselines()
    tariff_blocked = [f"{race} · #{sid}" for (race, sid), observations in price_observations(report, baselines).items()
                      for _, field in observations if field['decision'] == 'candidate'
                      and not tariff_allows_price(report, race, sid, field['observed'], baselines)]
    if tariff_blocked:
        summary.extend(['', 'Цены ожидают подтверждения действующим тарифом организатора.', '',
                        *[f"- {table_cell(label)}" for label in tariff_blocked]])
    if blocked:
        summary.extend(['', 'Одобренные записи, где требуется ручная правка или повторная сверка:', '',
                        *[f"- {table_cell(key)}" for key in blocked]])
    summary.extend(['', render_queue(queue, 'Вопросы для проверки').rstrip(), ''])
    statuses = {'observed': 'Данные получены', 'partial': 'Данные частичны или спорны', 'error': 'Ошибка'}
    registration_labels = {'observed': 'Явный статус', 'signal': 'Только сигнал', 'review': 'Требует проверки',
                           'missing': 'Нет данных', 'error': 'Ошибка источника'}
    summary.extend(['<details>', '<summary>Диагностика источников</summary>', '',
                    '| Источник | Состояние | Регистрация | Совпадения | Кандидаты | Наблюдения | Спорно |',
                    '|---|---|---|---:|---:|---:|---:|'])
    for result in report['sources']:
        decisions = [field['decision'] for field in result.get('fields', [])]
        counts = [decisions.count(key) for key in ('unchanged', 'candidate', 'observed_only', 'review')]
        status = result.get('status', 'error' if 'error' in result else 'observed')
        label = ' · '.join(value for value in (result['race'], result['source']) if value)
        registration = registration_labels.get(result.get('checks', {}).get('registration'), '—')
        summary.append(f"| {table_cell(label)} | {statuses[status]} | {registration} | {' | '.join(map(str, counts))} |")
    if errors := [result for result in report['sources'] if 'error' in result]:
        summary.extend(['', '### Ошибки источников', ''])
        for result in errors:
            message = table_cell(result['error'])
            if 'elapsed_seconds' in result:
                message += f". Этап {table_cell(result.get('error_phase', 'download'))}, затрачено {result['elapsed_seconds']} с"
            if result.get('fallback_error'):
                message += f". Резервная страница также не прочитана ({table_cell(result['fallback_error'])})"
            summary.append(f"- {table_cell(result['source'])}. {message}.")
    if recovered := [result for result in report['sources'] if result.get('primary_error')]:
        summary.extend(['', '### Даты с резервных страниц', ''])
        for result in recovered:
            url = safe_link(result.get('evidence_url', ''))
            link = f' [Резервная страница]({url})' if url else ''
            summary.append(f"- {table_cell(result['source'])}. Ошибка API ({table_cell(result['primary_error'])}).{link}")
    summary.extend(['', '</details>', ''])
    return '\n'.join(summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=Path('.pilot/report.json'))
    parser.add_argument('--previous-queue', type=Path, default=Path('.pilot/previous-queue.json'))
    parser.add_argument('--previous-freshness', type=Path, default=Path('.pilot/previous-freshness.json'))
    parser.add_argument('--previous-quality-history', type=Path, default=Path('.pilot/previous-quality-history.json'))
    parser.add_argument('--previous-inventory', type=Path, default=Path('.pilot/previous-inventory.json'))
    parser.add_argument('--decisions', type=Path, default=ROOT / 'pilot/review_decisions.json')
    parser.add_argument('--out-dir', type=Path, default=Path('.pilot'))
    parser.add_argument('--run-url', default='')
    parser.add_argument('--queue-only', action='store_true', help='Prepare a queue preview without a patch')
    parser.add_argument('--auto-apply', default=os.environ.get('AUTO_APPLY', 'off'))
    parser.add_argument('--auto-state', type=Path, default=Path('.pilot/previous-auto-state.json'))
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding='utf-8'))
    if report.get('input') != 'live' and not args.queue_only:
        raise ValueError('Only live runs can prepare a patch; use --queue-only to replay saved responses')
    previous = json.loads(args.previous_queue.read_text(encoding='utf-8')) if args.previous_queue.exists() else {}
    decisions = json.loads(args.decisions.read_text(encoding='utf-8'))
    baselines = load_baselines()
    before_inventory=json.loads(args.previous_inventory.read_text(encoding='utf-8')) if args.previous_inventory.exists() else {}
    inventory=update_inventory(report,baselines,before_inventory,decisions)
    queue, fresh = update_queue(report, baselines, previous, decisions)
    from pilot.abroad_date_alerts import update as update_abroad_date_alerts
    from pilot.race_additions import profiles as addition_profiles
    queue['abroad_date_alerts'] = update_abroad_date_alerts(
        report, baselines, addition_profiles(), previous.get('abroad_date_alerts', {}))
    from pilot.abroad_card import update as update_abroad_card
    queue['abroad_card_alerts'] = update_abroad_card(
        report, baselines, addition_profiles(), previous.get('abroad_card_alerts', {}))
    from pilot.executor_review import route_queue
    route_queue(queue,report,baselines)
    from pilot.executor_review import render as render_executor
    args.out_dir.mkdir(parents=True,exist_ok=True)
    (args.out_dir/'executor-documents.md').write_text(render_executor(queue['executor_documents']),encoding='utf-8')
    before = json.loads(args.previous_freshness.read_text(encoding='utf-8')) if args.previous_freshness.exists() else {}
    from pilot.foreign_commerce import observations as commerce_observations
    commerce = list(commerce_observations(report, baselines, addition_profiles()))
    freshness = update_freshness(report, baselines, before, queue['document_revisions'], commerce=commerce)
    from pilot.tier_monitor import update as update_tier,render as render_tier
    tier_path=args.out_dir/'previous-tier-health.json'
    tier=update_tier(report,baselines,json.loads(tier_path.read_text(encoding='utf-8')) if tier_path.exists() else {},commerce=commerce)
    args.out_dir.mkdir(parents=True,exist_ok=True)
    (args.out_dir/'tier-health.json').write_text(json.dumps(tier,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (args.out_dir/'tier-health.md').write_text(render_tier(tier),encoding='utf-8')
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    today = date.fromisoformat(report['day']) if report.get('day') else datetime.now(MOSCOW).date()
    details = json.loads((ROOT / 'work/race_details.json').read_text(encoding='utf-8-sig'))
    races = (ROOT / 'work/races.txt').read_text(encoding='utf-8-sig')
    args.out_dir.mkdir(parents=True, exist_ok=True)
    auto_targets = set()
    conflict_targets = set()
    auto_summary = ''
    (args.out_dir / 'auto-key.txt').unlink(missing_ok=True)
    if not args.queue_only:
        from pilot.auto_apply_live import load_state, reconcile, prepare, plan_id, render_body, git
        state = load_state(json.loads(args.auto_state.read_text(encoding='utf-8')) if args.auto_state.exists() else None)
        base_sha = git('rev-parse', 'HEAD') if args.auto_apply == 'on' or state['proposals'] else '0' * 40
        if state['proposals']:
            state = reconcile(state, os.environ['GITHUB_REPOSITORY'], base_sha)
        docs_path = args.out_dir / 'documents.json'
        documents = json.loads(docs_path.read_text(encoding='utf-8')) if docs_path.exists() else {}
        race_context = {name: dict(b, **details.get(name, {})) for name, b in baselines.items()}
        state, preview, plan, auto_files = prepare(report, documents, race_context, SOURCE_REGISTRY, details, races,
            state, base_sha, today.isoformat(), args.auto_apply, args.run_url)
        (args.out_dir / 'auto-state.json').write_text(json.dumps(state, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        from pilot.proposal_validation import write_executor
        write_executor(args.out_dir,preview.get('executor',[]))
        (args.out_dir / 'auto-preview.json').write_text(json.dumps(preview, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        auto_key = args.out_dir / 'auto-key.txt'
        auto_key.unlink(missing_ok=True)
        if plan:
            folder = args.out_dir / 'auto'
            folder.mkdir(exist_ok=True)
            for path, text in auto_files.items():
                (folder / Path(path).name).write_text(text, encoding='utf-8')
            (folder / 'body.md').write_text(render_body(plan, args.run_url), encoding='utf-8')
            auto_key.write_text(plan_id(plan)+'\n', encoding='ascii')
        auto_targets = {(c['race'], c['field'], c.get('slot_id')) for c in preview['automatic']}
        conflict_targets = {(c['race'], c['field'], c.get('slot_id'))
                            for c in preview.get('executor', []) if c.get('conflict')}
        auto_summary = ('## Автопринятие\n\n'
            + ('AUTO_APPLY=on. ' if args.auto_apply == 'on' else 'AUTO_APPLY выключен. ')
            + f"Подготовлено автоматических изменений: {len(plan['changes']) if plan else 0}. "
            + 'Применение — только отдельным PR бота после обязательных проверок.\n\n'
            + '[Неподтверждённые правки — исполнителю](preflight-rejections.md).\n\n'
            + '\n\n'.join(table_cell(a) for a in preview['alerts']) + '\n\n')
    if not args.queue_only and preview.get('policy_version') == 2:
        managed={(c['race_id'],c['field']) for c in [*preview['automatic'],*preview.get('executor',[])]
                 if not c.get('conflict')}
        conflicts={(c['race_id'],c['field']) for c in preview.get('owner',[])}
        queue['autopilot']=dict(policy_version=2,conflict_questions=preview.get('owner',[]),owner_conflicts=[list(c) for c in sorted(conflicts)],
                               managed=[list(c) for c in sorted(managed)])
        for row in queue['entries'].values():
            target = (row['race'], row['field'], (row.get('proposal_evidence') or {}).get('slot_id'))
            if (row['status']=='pending' and row.get('category')=='change'
                    and (row['race_id'],row['field']) in managed-conflicts and target not in conflict_targets):
                row['status']='resolved'; row['resolved_by']='autopilot-policy-v2'
    from pilot.queue_health import record
    preview_path=args.out_dir/'auto-preview.json'
    health_preview=json.loads(preview_path.read_text(encoding='utf-8')) if preview_path.exists() else {}
    record(args.out_dir,report,queue,health_preview)
    from pilot.daily_digest import decision_inbox, write_executor_queue
    from pilot.owner_decisions import base_data
    owner_path = args.out_dir / 'previous-owner-state.json'
    owner_state = json.loads(owner_path.read_text(encoding='utf-8')) if owner_path.exists() else {}
    in_progress = [row for plan in owner_state.get('proposals', {}).values()
                   if plan.get('outcome') == 'open' for row in plan['selected']]
    files, owner_baselines = base_data('HEAD')
    _, executor_items, _ = decision_inbox(
        queue, today.isoformat(), files=files, baselines=owner_baselines,
        failures=[result['url'] for result in report['sources'] if 'error' in result],
        automatic=health_preview.get('automatic', []), in_progress=in_progress)
    write_executor_queue(args.out_dir, queue, executor_items)
    proposed, blocked = [], []
    if not args.queue_only and report.get('status') not in ('failed', 'skipped'):
        proposed = propose_prices(report, details, queue=queue, baselines=baselines,
                                  approved_only=args.auto_apply == 'on', exclude=auto_targets | conflict_targets)
        manual_queue = deepcopy(queue)
        for item in manual_queue['entries'].values():
            proof = item.get('proposal_evidence') or {}
            target = (item['race'], item['field'], None if item['field'] == 'registration' else proof.get('slot_id'))
            if target in auto_targets | conflict_targets:
                item['status'] = 'pending'
        races, approved, blocked = propose_approved(manual_queue, fresh, baselines, races, details)
        priced = {(item['race'], item['km']) for item in proposed}
        blocked = [key for key in blocked if not (
            queue['entries'][key]['field'] == 'price_rub'
            and (queue['entries'][key]['race'], queue['entries'][key]['proposal_evidence'].get('slot_km')) in priced)]
        proposed.extend(approved)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    previous_quality = json.loads(args.previous_quality_history.read_text(encoding='utf-8')) if args.previous_quality_history.exists() else {}
    quality = update_history(previous_quality, report, queue, previous, args.run_url)
    coverage = build_coverage(freshness, baselines, report, queue, today,inventory)
    (args.out_dir / 'course-inventory.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (args.out_dir / 'course-inventory.md').write_text(render_inventory(inventory),encoding='utf-8')
    (args.out_dir / 'coverage.json').write_text(json.dumps(coverage, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (args.out_dir / 'coverage.md').write_text(render_coverage(coverage), encoding='utf-8')
    from pilot.owner_automation import generate
    generate(args.out_dir / 'OWNER-AUTOMATION.md', enabled=args.auto_apply, day=today.isoformat(),
             saved=dict(queue=queue, coverage=coverage,tier_health=tier))
    (args.out_dir / 'quality-history.json').write_text(json.dumps(quality, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (args.out_dir / 'quality-history.md').write_text(render_history(quality), encoding='utf-8')
    (args.out_dir / 'summary.md').write_text(auto_summary + render_summary(report, proposed, args.run_url, queue=queue, blocked=blocked)
                                            + '\n' + render_coverage(coverage, include_races=False),
                                            encoding='utf-8')
    (args.out_dir / 'draft-body.md').write_text(render_draft_body(proposed,args.run_url,queue),encoding='utf-8')
    (args.out_dir / 'review-state.json').write_text(json.dumps(queue, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (args.out_dir / 'weekly-review.md').write_text(render_queue(queue, 'Еженедельная проверка документов', weekly=True), encoding='utf-8')
    (args.out_dir / 'review-queue.md').write_text(
        render_queue(queue) + '\n[Исполнителю: неподтверждённые правки](preflight-rejections.md) · [Состав дистанций](course-inventory.md) · [Покрытие по полям](coverage.md) · [Свежесть полей календаря](freshness.md) · [Качество сборщика](quality-history.md)\n', encoding='utf-8')
    (args.out_dir / 'freshness.json').write_text(json.dumps(freshness, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (args.out_dir / 'freshness.md').write_text(render_freshness(freshness, baselines, today), encoding='utf-8')
    outputs = tuple(args.out_dir / name for name in ('race_details.json', 'races.txt', 'draft-key.txt'))
    if proposed:
        outputs[0].write_text(json.dumps(details, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        outputs[1].write_text(races, encoding='utf-8')
        outputs[2].write_text(draft_id(proposed) + '\n', encoding='ascii')
    else:
        for path in outputs:
            path.unlink(missing_ok=True)
    print(f"Pending review: {sum(item['status'] == 'pending' for item in queue['entries'].values())}; draft fields: {len(proposed)}")


if __name__ == '__main__':
    main()
