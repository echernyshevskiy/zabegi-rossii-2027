"""Мэрство на странице: корона в строке, строка в карточке и два фильтра.

Список мэров меняется каждый месяц, поэтому частные случаи проверяются на мэрах, подставленных
в копию страницы, а по настоящим данным — только то, что верно при любом списке.
"""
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
from test_card_details import build, check_live_site, freeze_browser_date  # noqa: E402

PROBE = r'''
;(()=>{
  const out={};
  const clean=value=>value.replace(/\s/g,' ');
  const press=id=>get(id).click();
  const pressed=()=>['quick-mayor','quick-no-mayor'].map(id=>get(id).getAttribute('aria-pressed'));
  const chips=()=>[...get('catalog-filters').children].map(chip=>chip.textContent);
  const rows=()=>[...document.querySelectorAll('article.race')];
  try {
    const all=races.length,exact=races.filter(race=>race.mayor&&!race.mayor.near);
    // Настоящие данные: корона есть ровно у стартов с точным совпадением и стоит перед названием города.
    out.real={exact:exact.length,near:races.filter(race=>race.mayor?.near).length,
      crowns:document.querySelectorAll('.cell-place .mayor-crown').length,
      wrong:rows().filter(row=>{
        const race=row.teamRace,word=row.querySelector('.cell-place .mayor-word');
        if (!race.mayor||race.mayor.near) return Boolean(word);
        return !word||!clean(word.parentNode.textContent.slice(word.parentNode.textContent.indexOf(word.textContent)))
          .toLocaleLowerCase('ru').replaceAll('ё','е').startsWith(race.mayor.city.toLocaleLowerCase('ru').replaceAll('ё','е'));
      }).map(row=>row.teamRace.id),
      weekend:Boolean(get('quick-weekend')||quickLabels.weekend),
      order:[...document.querySelectorAll('.quick-filter')].map(button=>button.dataset.filter),
      tops:[...new Set([...document.querySelectorAll('.quick-filter')].map(button=>Math.round(button.getBoundingClientRect().top)))].length,
      width:window.innerWidth,fits:document.documentElement.scrollWidth<=window.innerWidth,
      color:getComputedStyle(document.querySelector('.mayor-crown')).color};
    // Подставные мэры на настоящих стартах.
    for (const race of races) delete race.mayor;
    const [a,b,c,d]=races.filter(race=>!race.abroad&&race.detail?.slots?.length);
    Object.assign(a,{place:'Пушкин — Санкт-Петербург',mayor:{city:'Санкт-Петербург',km:84.7}});
    Object.assign(b,{place:'Роза Хутор, горный кластер Сочи',mayor:{city:'Сочи'}});
    Object.assign(c,{place:'Окрестности Пятигорска',mayor:{city:'Кисловодск',km:20,near:true}});
    refresh();
    const card=race=>get('race-detail-'+race.id),toggle=race=>get('race-button-'+race.id);
    const row=race=>toggle(race).closest('.race');
    out.rows=[a,b,c,d].map(race=>{
      const word=row(race).querySelector('.cell-place .mayor-word'),mark=word?.querySelector('.mayor-crown');
      return word?[word.previousSibling?.textContent||'',word.textContent,mark.getAttribute('aria-label'),mark.title,
        word.firstChild===mark,getComputedStyle(word).whiteSpace]:null;
    });
    const mark=row(a).querySelector('.mayor-crown'),box=mark.getBoundingClientRect();
    row(a).scrollIntoView({block:'center',behavior:'instant'});
    const at=mark.getBoundingClientRect();
    const hit=document.elementFromPoint(at.x+at.width/2,at.y+at.height/2);
    out.hover=mark.contains(hit);
    mark.click();
    out.clickOpens=!card(a).hidden;
    out.cards=[a,b,c,d].map(race=>{
      if (card(race).hidden) toggle(race).click();
      const line=card(race).querySelector('.mayor-line');
      return line?[clean(line.textContent),line.parentNode.firstChild===line,Boolean(line.querySelector('.mayor-crown svg'))]:null;
    });
    // Фильтры.
    press('quick-mayor');
    out.has={ids:visible.map(race=>race.id).sort(),expect:[a,b,c].map(race=>race.id).sort(),pressed:pressed(),chips:chips()};
    press('quick-no-mayor');
    out.none={count:visible.length,expect:all-3,marked:visible.filter(race=>race.mayor).length,pressed:pressed(),chips:chips()};
    setCatalogMode('month');out.month=visible.length;
    setCatalogMode('map');out.map=visible.length;
    setCatalogMode('list');
    get('reset').click();
    out.reset={count:visible.length===all,pressed:pressed(),chips:chips()};
    press('quick-mayor');controls.query.value='нетакогозабега';refresh();
    get('undo-filter').click();
    const undone=activeFilters.has('query');
    get('restore-filter').click();
    out.undo={undone,restored:controls.query.value,pressed:pressed()};
    press('quick-mayor');
    out.off={pressed:pressed(),chips:chips()};
  } catch (error) {out.error=String(error&&error.stack||error);}
  const pre=document.createElement('pre');pre.id='mayor-probe';pre.textContent=JSON.stringify(out);document.body.append(pre);
})();
'''


class MayorViewTests(unittest.TestCase):
    def test_crown_card_line_and_filters(self):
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
                output.write(PROBE)
            freeze_browser_date(script)
            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=directory)
            handler.func.log_message = lambda *args: None
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                for _ in range(3):
                    dom = check_live_site.dump_dom([chrome, '--headless=new', '--disable-gpu', '--no-sandbox',
                        '--window-size=1280,900', '--virtual-time-budget=60000',
                        '--host-resolver-rules=MAP * 0.0.0.0, EXCLUDE 127.0.0.1',
                        '--dump-dom', f'http://127.0.0.1:{server.server_port}/index.html'], 90)
                    if dom and 'id="mayor-probe"' in dom:
                        break
            finally:
                server.shutdown()
                server.server_close()
        found = re.search(r'<pre id="mayor-probe">(.*?)</pre>', dom or '', re.S)
        self.assertTrue(found, 'страница не отрисовалась')
        result = json.loads(html.unescape(found[1]))
        self.assertNotIn('error', result, result.get('error'))

        real = result['real']
        self.assertEqual(real['crowns'], real['exact'])
        self.assertEqual(real['wrong'], [])
        self.assertFalse(real['weekend'])
        self.assertEqual(real['order'], ['mine', 'teamWant', 'teamRun', 'supportPoint', 'mayor', 'noMayor',
                                         'registration', 'majors'])
        self.assertEqual((real['tops'], real['fits']), (1, True), f"кнопки в одну строку, ширина {real['width']}")
        self.assertEqual(real['color'], 'rgb(138, 90, 0)')
        spb, sochi, near, nobody = result['rows']
        self.assertEqual(spb[1:], ['Санкт-Петербург', 'Есть мэр', 'Есть мэр', True, 'nowrap'])
        self.assertTrue(spb[0].startswith('Пушкин'))
        self.assertEqual(sochi[1], 'Сочи')
        self.assertEqual((near, nobody), (None, None))
        self.assertTrue(result['hover'], 'подсказку короны не должна закрывать кнопка строки')
        self.assertTrue(result['clickOpens'])
        self.assertEqual(result['cards'], [
            ['Есть мэр · Санкт-Петербург · 84,7 км', True, True],
            ['Есть мэр · Сочи', True, True],
            ['Есть мэр рядом · Кисловодск · набег 20 км', True, True], None])
        self.assertEqual(result['has']['ids'], result['has']['expect'])
        self.assertEqual(result['has']['pressed'], ['true', 'false'])
        self.assertEqual(result['has']['chips'], ['Есть мэр'])
        none = result['none']
        self.assertEqual((none['count'], none['marked'], none['pressed']), (none['expect'], 0, ['false', 'true']))
        self.assertEqual(none['chips'], ['Мэра ещё нет'])
        self.assertEqual((result['month'], result['map']), (none['count'], none['count']))
        self.assertEqual(result['reset'], {'count': True, 'pressed': ['false', 'false'], 'chips': []})
        self.assertEqual(result['undo'], {'undone': False, 'restored': 'нетакогозабега', 'pressed': ['true', 'false']})
        self.assertEqual(result['off']['pressed'], ['false', 'false'])


if __name__ == '__main__':
    unittest.main()
