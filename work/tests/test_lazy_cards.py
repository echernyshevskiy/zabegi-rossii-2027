"""Содержимое карточки строится при первом раскрытии и не остаётся устаревшим."""
import functools
import html
import http.server
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_card_details import WORK, Flaky, build, check_live_site, constant, freeze_browser_date  # noqa: E402

# Дописывается в конец основного скрипта тестовой копии. Первый запрос подробностей срывается
# (Flaky), поэтому есть обе стадии: до их прихода и после. Отметки никуда не отправляются.
PROBE = r'''
;(async()=>{
  const out={};
  const wait=check=>new Promise((done,fail)=>{const end=Date.now()+20000,step=()=>check()?done():Date.now()>end?fail(Error('timeout')):setTimeout(step,50);step();});
  const card=id=>get('race-detail-'+id),toggle=id=>get('race-button-'+id);
  const filled=()=>[...document.querySelectorAll('.race-detail')].filter(node=>node.childNodes.length).map(node=>Number(node.id.slice(12)));
  const pressed=(id,slot)=>card(id).querySelector('.save-distance[data-option="'+optionKey(slot)+'"]').getAttribute('aria-pressed');
  const type=value=>{controls.query.value=value;controls.query.dispatchEvent(new Event('input',{bubbles:true}));};
  try {
    await wait(()=>detailsState==='failed');
    // Описания лежат в файле подробностей, которого ещё нет: берём старты, у которых оно будет.
    const described=new Set(__DESCRIBED__);
    const pool=races.filter(race=>described.has(race.id)&&(race.detail?.slots?.length||0)>1&&!race.major&&!race.abroad&&
      // Без детских и повторов: у каждой дистанции есть своя строка с отметкой.
      race.detail.slots.every(slot=>slot.audience!=='kids')&&new Set(race.detail.slots.map(slot=>slot.km)).size===race.detail.slots.length);
    const [a,b,c,d,e]=pool;
    out.start={cards:document.querySelectorAll('.race-detail').length,filled:filled(),
      elements:document.getElementsByTagName('*').length,
      controls:toggle(a.id).getAttribute('aria-controls')===card(a.id).id,hidden:card(a.id).hidden};
    // Контуры карты страница качает в фоне сама — они к раскрытию не относятся.
    const resources=()=>performance.getEntriesByType('resource').map(entry=>entry.name).filter(name=>!/script\.google|\/(map|world)\.|favicon/.test(name));
    const before=resources().length;
    // Раскрытие до прихода подробностей, повторное раскрытие тем же содержимым.
    toggle(a.id).click();
    const planning=card(a.id).firstChild;
    out.opened={filled:filled(),failedNotice:Boolean(card(a.id).querySelector('.race-details-retry'))};
    toggle(a.id).click();toggle(a.id).click();
    out.reopened={same:card(a.id).firstChild===planning&&card(a.id).childNodes.length===1,
      expanded:toggle(a.id).getAttribute('aria-expanded')};
    await new Promise(done=>setTimeout(done,500));
    out.requests=resources().slice(before);
    toggle(a.id).click();
    // Отметка сделана до постройки карточки: построенная карточка её показывает.
    savedRaces.set(String(b.id),{want:true,bought:new Set([optionKey(b.detail.slots[0])]),previous:[]});
    toggle(b.id).click();
    out.saved={mine:pressed(b.id,b.detail.slots[0]),other:pressed(b.id,b.detail.slots[1])};
    // Отметка из карточки переживает закрытие и перерисовку списка.
    card(b.id).querySelector('.save-distance[data-option="'+optionKey(b.detail.slots[1])+'"]').click();
    toggle(b.id).click();type(b.name);type('');
    out.redrawnClosed={filled:filled().includes(b.id)};
    toggle(b.id).click();out.redrawn={mine:pressed(b.id,b.detail.slots[1])};
    // Раскрытая карточка переживает перерисовку списка раскрытой и заполненной.
    type(b.name);out.kept={open:!card(b.id).hidden,rows:card(b.id).querySelectorAll('.course-details tbody tr').length};type('');
    toggle(a.id).click();toggle(a.id).click();  // a построена и закрыта
    loadDetails();
    await wait(()=>detailsState==='ready');
    out.arrived={untouched:card(c.id).childNodes.length,waiting:document.querySelectorAll('.race-details-wait').length};
    toggle(a.id).click();
    out.builtBefore={description:Boolean(card(a.id).querySelector('.race-description'))};
    toggle(a.id).click();
    toggle(c.id).click();
    out.builtAfter={description:Boolean(card(c.id).querySelector('.race-description')),
      about:Boolean(card(c.id).querySelector('.race-about')),waiting:card(c.id).querySelectorAll('.race-details-wait').length};
    // Общие отметки и вход пришли, когда одна карточка раскрыта, а другая ещё не строилась.
    const group=count=>({count,members:[{id:7,nick:'Тестовый_атлет'}]});
    const marks=Object.fromEntries([c,d].map(race=>[race.id,{want:group(1),run:group(1),
      distances:{[race.detail.slots[0].id]:group(1)}}]));
    const state={...teamReader.state(),phase:'ready',hasKey:true,awaiting:false,memberId:7,persistent:true,
      me:{id:7,nick:'Тестовый_атлет',status:'active'},operations:[],cached:false,accessError:'',syncError:'',
      snapshot:{races:marks,supportPoints:[{raceId:d.id,distanceId:null}]},
      own:[c,d].map(race=>({raceId:race.id,kind:'купил',distanceId:race.detail.slots[0].id}))};
    renderTeamState(state);
    const summary=id=>card(id).querySelector('.team-race-summary')?.textContent||'';
    out.team={};
    for (const [key,race] of [['open',c],['fresh',d]]) {
      if (card(race.id).hidden) toggle(race.id).click();
      out.team[key]={summary:summary(race.id),bought:pressed(race.id,race.detail.slots[0]),
        support:card(race.id).querySelectorAll('.support-details').length};
    }
    // Нажатие в построенной после входа карточке уходит на сервер (здесь — в подмену) со снятием отметки.
    const sent=[];teamReader.write=mark=>sent.push(mark);
    card(d.id).querySelector('.save-distance[data-option="'+optionKey(d.detail.slots[0])+'"]').click();
    out.write=sent.map(mark=>[mark.raceId===d.id,mark.kind,mark.state]);
    // Несохранившаяся отметка видна в карточке, построенной уже после сбоя.
    toggle(d.id).click();
    renderTeamState({...state,operations:[{status:'error',message:'Не удалось сохранить',
      mark:{raceId:d.id,kind:'купил',distanceId:d.detail.slots[1].id,state:'поставить'}}]});
    toggle(d.id).click();
    out.failedSave=card(d.id).querySelector('.save-distance[data-option="'+optionKey(d.detail.slots[1])+'"]').classList.contains('save-error');
    // Переход из календаря и карты открывает нужную карточку и ставит на неё фокус.
    setCatalogMode('month');showRace(e.id);
    await wait(()=>!card(e.id)?.hidden);
    out.month={rows:card(e.id).querySelectorAll('.course-details tbody tr').length,focus:document.activeElement.id==='race-button-'+e.id};
    const f=pool[5];
    setCatalogMode('map');selectCalendarMonth(monthOf(f.start));controls.month.value='';refresh();showRace(f.id);
    out.map={rows:card(f.id).querySelectorAll('.course-details tbody tr').length,focus:document.activeElement.id==='race-button-'+f.id};
    // Раскрывается каждая карточка на настоящих данных. Карточки строятся только по нажатию,
    // и проверка живого сайта сломанную не увидит: эта — единственное, что не пускает такие данные в main.
    setCatalogMode('list');
    for (const control of Object.values(controls)) control.value='';
    selected=[];pointFilter=null;quickFilters.clear();refresh();
    const broken=[];
    for (const race of races) {
      try {
        if (card(race.id).hidden) toggle(race.id).click();
        if (!card(race.id).querySelector('.race-planning .race-about, .race-planning .course-details, .race-planning .race-calendar')) broken.push(race.id);
      } catch (error) {broken.push(race.id+': '+error.message);}
    }
    out.every={total:races.length,rows:document.querySelectorAll('article.race').length,broken};
  } catch (error) {out.error=String(error&&error.stack||error)+' '+detailsState;}
  const pre=document.createElement('pre');pre.id='lazy-probe';pre.textContent=JSON.stringify(out);document.body.append(pre);
})();
'''


class LazyCardTests(unittest.TestCase):
    def test_card_content_is_built_on_first_open_and_stays_current(self):
        chrome = check_live_site.browser()
        if not chrome:
            if os.environ.get('CI'):
                self.fail('Chrome не найден: проверка страницы в браузере обязательна в CI')
            self.skipTest('Chrome не найден')
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)/'index.html'
            build(site, '--web-assets')
            script = next((site.parent/'assets').glob('calendar.*.js'))
            with script.open('a', encoding='utf-8') as output:
                races = json.loads((WORK/'race_details.json').read_text(encoding='utf-8-sig'))
                names = {name for name, detail in races.items() if detail.get('description')}
                records = constant(script.read_text(encoding='utf-8'), 'races', r'\[')
                described = [race['id'] for race in records if race['name'] in names]
                output.write(PROBE.replace('__DESCRIBED__', json.dumps(described)))
            freeze_browser_date(script)
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Flaky, directory=directory))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                for _ in range(3):
                    Flaky.requests = []
                    dom = check_live_site.dump_dom([chrome, '--headless=new', '--disable-gpu', '--no-sandbox',
                        '--virtual-time-budget=60000', '--host-resolver-rules=MAP * 0.0.0.0, EXCLUDE 127.0.0.1',
                        '--dump-dom', f'http://127.0.0.1:{server.server_port}/index.html'], 90)
                    if dom and 'id="lazy-probe"' in dom:
                        break
            finally:
                server.shutdown()
                server.server_close()
        found = re.search(r'<pre id="lazy-probe">(.*?)</pre>', dom or '', re.S)
        self.assertTrue(found, 'страница не отрисовалась')
        result = json.loads(html.unescape(found[1]))
        self.assertNotIn('error', result, result.get('error'))

        start = result['start']
        self.assertGreater(start['cards'], 300)
        self.assertEqual(start['filled'], [])
        # Заполненные заранее карточки давали около 35 000 элементов.
        self.assertLess(start['elements'], start['cards'] * 45)
        self.assertEqual((start['controls'], start['hidden']), (True, True))
        self.assertEqual(len(result['opened']['filled']), 1)
        self.assertTrue(result['opened']['failedNotice'])
        self.assertEqual(result['reopened'], {'same': True, 'expanded': 'true'})
        self.assertEqual(result['requests'], [], 'раскрытие карточки ничего не скачивает')
        self.assertEqual(result['saved'], {'mine': 'true', 'other': 'false'})
        self.assertEqual(result['redrawnClosed'], {'filled': False})
        self.assertEqual(result['redrawn'], {'mine': 'true'})
        self.assertTrue(result['kept']['open'])
        self.assertGreater(result['kept']['rows'], 1)
        self.assertEqual(result['arrived'], {'untouched': 0, 'waiting': 0})
        self.assertEqual(result['builtBefore'], {'description': True})
        self.assertEqual(result['builtAfter'], {'description': True, 'about': True, 'waiting': 0})
        for key in ('open', 'fresh'):
            self.assertIn('Тестовый_', result['team'][key]['summary'], key)
            self.assertEqual(result['team'][key]['bought'], 'true', key)
        self.assertEqual((result['team']['open']['support'], result['team']['fresh']['support']), (0, 1))
        self.assertEqual(result['write'], [[True, 'купил', 'снять']])
        self.assertTrue(result['failedSave'])
        self.assertEqual(result['every']['rows'], result['every']['total'])
        self.assertEqual(result['every']['broken'], [], 'эти карточки не открываются')
        for key in ('month', 'map'):
            self.assertGreater(result[key]['rows'], 1, key)
            self.assertTrue(result[key]['focus'], key)


if __name__ == '__main__':
    unittest.main()
