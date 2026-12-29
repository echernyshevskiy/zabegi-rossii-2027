"""Отметка перестраивает только свой старт, а страница остаётся такой же, как после полной перерисовки."""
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
from test_card_details import build, check_live_site  # noqa: E402

KEY = 'ab' * 32

# Подмена сервера отметок прямо в странице: вставляется до всех скриптов, настоящий сервер не вызывается.
SERVER = r'''<script>
window.fake=(()=>{
  const marks=new Set(),log=[],server={delay:300,fail:[],log,marks,busy:new Set(),overlaps:0};
  const nick=id=>id===1?'Проверяющий':'Участник_'+id;
  server.set=(member,raceId,kind,distanceId,state)=>{
    const name=[member,raceId,kind,String(distanceId)].join('|');
    if (state==='поставить') marks.add(name); else marks.delete(name);
  };
  const parsed=()=>[...marks].map(name=>{const [member,raceId,kind,distanceId]=name.split('|');
    return {member:Number(member),raceId:Number(raceId),kind,distanceId:distanceId==='null'?null:Number(distanceId)};});
  server.own=()=>parsed().filter(m=>m.member===1).map(m=>[m.raceId,m.kind,m.distanceId].join(':')).sort();
  function data(member) {
    const races={},all=parsed();
    const group=ids=>{const list=[...new Set(ids)].sort((a,b)=>a-b);
      return member?{count:list.length,members:list.map(id=>({id,nick:nick(id)}))}:{count:list.length};};
    for (const id of new Set(all.map(m=>m.raceId))) {
      const own=all.filter(m=>m.raceId===id),buyers=own.filter(m=>m.kind==='купил');
      const bought=new Set(buyers.map(m=>m.member));
      races[id]={want:group(own.filter(m=>m.kind==='хочу'&&!bought.has(m.member)).map(m=>m.member)),run:group(bought),
        distances:Object.fromEntries([...new Set(buyers.map(m=>m.distanceId))].map(d=>[d,group(buyers.filter(m=>m.distanceId===d).map(m=>m.member))]))};
    }
    const result={protocol:'team-marks-v1',ok:true,races,supportPoints:server.points||[]};
    if (member) Object.assign(result,{me:{id:1,nick:nick(1),status:'active'},
      own:all.filter(m=>m.member===1).map(({raceId,kind,distanceId})=>({raceId,kind,distanceId}))});
    return result;
  }
  const realFetch=window.fetch.bind(window);
  window.fetch=async(url,options={})=>{
    if (!String(url).includes('script.google.com')) return realFetch(url,options);
    const reply=value=>({ok:true,status:200,json:async()=>value});
    const wait=()=>new Promise(done=>setTimeout(done,server.delay));
    if (options.method!=='POST') {
      if (server.failRead) {server.failRead--;await wait();throw Error('network');}
      const value=data(new URL(url).searchParams.has('key'));await wait();return reply(value);
    }
    const body=JSON.parse(options.body),name=[body.raceId,body.kind,body.distanceId].join(':');
    if (server.busy.has(name)) server.overlaps++;
    server.busy.add(name);
    if (body.action) return reply({ok:true});
    const mode=server.fail.shift()||'ok';
    log.push({body:options.body,mode});
    await wait();server.busy.delete(name);
    if (mode==='network') throw Error('network');
    if (mode==='rejected') return reply({protocol:'team-marks-v1',ok:false,error:'rate_limit'});
    server.set(1,body.raceId,body.kind,body.distanceId,body.state);
    if (mode==='lost') throw Error('lost');
    const {requestId,raceId,kind,distanceId,state}=body;
    return reply({...data(true),receipt:{requestId,raceId,kind,distanceId,state}});
  };
  return server;
})();
</script>'''

PROBE = r'''
;(async()=>{
  const out={steps:0,differences:[],patches:0,unread:0};
  const sleep=ms=>new Promise(done=>setTimeout(done,ms));
  const wait=async check=>{const end=Date.now()+60000;while (!check()) {if (Date.now()>end) throw Error('timeout '+check);await sleep(50);}};
  const idle=()=>!teamReader.state().writing&&teamReader.state().phase==='ready';
  let seed=20261229;
  const random=n=>{seed=(Math.imul(seed,1103515245)+12345)>>>0;return Math.floor(seed/4294967296*n);};
  const pick=list=>list[random(list.length)];
  let full=0;const drawAll=refresh;refresh=()=>{full++;drawAll();};
  const scroller=()=>document.querySelector('.page-scroll');
  const expanded=()=>[...document.querySelectorAll('.course-disclosure[aria-expanded="true"]')].map(b=>b.getAttribute('aria-controls'));
  // Всё, что зависит от отметок: каталог целиком (список, счётчики, карта, календарь) и шапка входа.
  const snapshot=()=>['catalog','team-account','team-write-status','filters'].map(id=>get(id)?.outerHTML||'').join('\n')
    .replace(/(<span class="option-save-feedback" role="status">)[^<]*/g,'$1');
  function compare(step) {
    const before=snapshot(),open=expanded();
    // Закрытые, но уже построенные карточки остаются в нетронутых строках: строим их и в перерисованных,
    // чтобы сравнить, не устарело ли в них что-нибудь.
    const built=[...document.querySelectorAll('.race-detail[hidden]')].filter(node=>node.firstChild).map(node=>node.id.slice(12));
    drawAll();
    for (const id of built) {get('race-button-'+id)?.click();get('race-button-'+id)?.click();}
    for (const id of open) document.querySelector('.course-disclosure[aria-controls="'+id+'"]')?.click();
    const after=snapshot();
    out.steps++;
    if (before!==after&&out.differences.length<3) {
      let at=0;while (before[at]===after[at]) at++;
      out.differences.push({step,shown:before.slice(at-200,at+200),redrawn:after.slice(at-200,at+200)});
    }
  }
  try {
    await wait(()=>idle()&&!teamReader.state().cached);
    teamReader.acknowledge();
    const pool=races.filter(r=>!r.abroad&&(r.detail?.slots?.length||0)>1).slice(40,52);
    const rows=()=>[...get('races').children];
    const heart=id=>document.querySelector('[data-saved-race="'+id+'"]:not([data-option])');
    const card=id=>get('race-detail-'+id);
    const openCard=id=>{if (card(id)?.hidden) get('race-button-'+id).click();};
    const slots=id=>[...card(id)?.querySelectorAll('.save-distance')||[]];

    // 1. Без фильтров отметка не перерисовывает список: соседние строки — те же узлы, фокус и прокрутка на месте.
    const [a,b]=pool;
    openCard(a.id);openCard(b.id);
    const before=rows(),mine=get('race-button-'+a.id).closest('.race');
    heart(a.id).scrollIntoView({block:'center'});heart(a.id).focus({preventScroll:true});
    const scroll=scroller().scrollTop;full=0;
    heart(a.id).click();
    out.immediate={pressed:heart(a.id).getAttribute('aria-pressed'),saving:heart(a.id).classList.contains('is-saving'),
      focus:document.activeElement===heart(a.id),scroll:scroller().scrollTop===scroll};
    await wait(idle);await sleep(1000);
    const after=rows();
    out.simple={full,others:before.filter((row,i)=>row!==after[i]).length,replaced:!mine.isConnected,
      focus:document.activeElement===heart(a.id),scroll:scroller().scrollTop===scroll,
      count:get('race-team-'+a.id).textContent,posts:fake.log.filter(e=>e.body.includes('raceId')).length};
    compare('heart saved');
    // Развёрнутые дистанции не сворачиваются, когда меняется отметка того же старта.
    controls.distance.value='ten';refresh();
    const folded=rows().map(row=>row.teamRace.id).find(id=>{openCard(id);return card(id).querySelector('.course-disclosure');});
    card(folded).querySelector('.course-disclosure').click();
    full=0;slots(folded).at(-1).click();await wait(idle);await sleep(1000);
    out.disclosure={full,open:card(folded).querySelector('.course-disclosure').getAttribute('aria-expanded')};
    compare('disclosure');
    controls.distance.value='';refresh();
    // 2. Отметка меняет состав списка — список перерисовывается целиком и старт из него уходит.
    quickFilters.add('mine');refresh();
    openCard(a.id);full=0;heart(a.id).click();
    out.filtered={gone:!get('race-button-'+a.id),full:full>0};
    compare('mine');await wait(idle);await sleep(1000);compare('mine saved');
    quickFilters.clear();refresh();
    // 3. Много изменений сразу — полная перерисовка.
    for (const race of races.slice(0,80)) fake.set(3,race.id,'хочу',null,'поставить');
    full=0;await teamReader.refresh();out.bulk=full>0;compare('bulk');

    // 4. Случайные последовательности: фильтры, виды, карточки, ошибки и задержки сервера, чужие отметки.
    const actions=[
      ()=>{const b=heart(pick(pool).id);b?.click();},
      ()=>{const b=heart(pick(pool).id);b?.click();},
      ()=>{const race=pick(pool);if (get('race-button-'+race.id)) {openCard(race.id);pick(slots(race.id))?.click();}},
      ()=>{const race=pick(pool);if (get('race-button-'+race.id)) {openCard(race.id);pick(slots(race.id))?.click();pick(slots(race.id))?.click();}},
      ()=>{const b=heart(pick(pool).id);if (b) {b.click();heart(Number(b.dataset.savedRace))?.click();}},
      ()=>{const race=pick(pool);get('race-button-'+race.id)?.click();},
      ()=>{const race=pick(pool);card(race.id)?.querySelector('.course-disclosure')?.click();},
      ()=>{pick([...document.querySelectorAll('[id^="team-write-retry-"]')])?.click();},
      ()=>{fake.fail.push(pick(['network','rejected','lost']));},
      ()=>{fake.delay=pick([20,300,2000]);},
      ()=>{fake.set(pick([2,3,4]),pick(pool).id,'хочу',null,pick(['поставить','снять']));teamReader.refresh({source:'auto'});},
      ()=>{const race=pick(pool);fake.set(2,race.id,'купил',race.detail.slots[0].id,pick(['поставить','снять']));teamReader.refresh();},
      ()=>{const race=pick(pool);fake.points=pick([[],[{raceId:race.id,distanceId:null}],[{raceId:race.id,distanceId:race.detail.slots[0].id}]]);teamReader.refresh();},
      // Сорвавшееся чтение и повторное.
      ()=>{fake.failRead=1;teamReader.refresh();},
      ()=>{teamReader.refresh();},
    ];
    const views=[
      ()=>{for (const control of Object.values(controls)) control.value='';quickFilters.clear();setCatalogMode('list');refresh();},
      ()=>{quickFilters.clear();quickFilters.add(pick(['mine','teamWant','teamRun','supportPoint']));refresh();},
      ()=>{controls.distance.value=pick(['','ten','half']);refresh();},
      ()=>{setCatalogMode('month');selectCalendarMonth(monthOf(pool[0].start));openMonthDay(pool[0].start);},
      ()=>{setCatalogMode('map');},
    ];
    for (let step=0;step<160;step++) {
      if (step%16===0) {(step%64===0?views[0]:pick(views))();}
      const action=random(actions.length);
      full=0;const drawn=rows();actions[action]();
      if (teamReader.state().phase==='unavailable') out.unread++;
      if (!full&&drawn.some((row,i)=>row!==rows()[i])) out.patches++;
      // Сравниваем не после каждого шага: несколько обновлений подряд на одних и тех же строках.
      if (random(2)) compare(step+' action '+action);
      if (random(3)) {await sleep(pick([1,50,400,2500]));if (random(2)) compare(step+' later');}
    }
    views[0]();fake.fail.length=0;fake.failRead=0;fake.delay=20;await teamReader.refresh();
    // Всё несохранившееся повторяем: ни одна отметка не должна потеряться.
    await wait(idle);
    for (let i=0;i<40&&teamReader.state().operations.length;i++) {
      document.querySelector('[id^="team-write-retry-header"]')?.click();await wait(idle);
    }
    await teamReader.refresh();await sleep(500);compare('end');
    out.marks={server:fake.own(),page:teamReader.state().own.map(m=>[m.raceId,m.kind,m.distanceId].join(':')).sort(),
      shown:[...document.querySelectorAll('.save-race.is-saved')].map(b=>Number(b.dataset.savedRace)).sort((a,b)=>a-b),
      pending:teamReader.state().operations.length,overlaps:fake.overlaps,posts:fake.log.length,
      failed:fake.log.filter(entry=>entry.mode!=='ok').length};
    // 5. Гость: чужие отметки меняют только свой старт.
    await teamReader.logout();await wait(idle);
    full=0;fake.set(4,a.id,'хочу',null,'поставить');fake.set(5,a.id,'хочу',null,'поставить');
    const guestRows=rows();await teamReader.refresh();
    out.guest={full,changed:guestRows.filter((row,i)=>row!==rows()[i]).length};
    compare('guest');
    heart(a.id).click();heart(b.id).click();fake.set(2,b.id,'хочу',null,'поставить');await teamReader.refresh();compare('guest local');
  } catch (error) {out.error=String(error&&error.stack||error);}
  const pre=document.createElement('pre');pre.id='patch-probe';pre.textContent=JSON.stringify(out);document.body.append(pre);
})();
'''


class MarkPatchTests(unittest.TestCase):
    def test_marks_patch_rows_and_match_a_full_redraw(self):
        chrome = check_live_site.browser()
        if not chrome:
            if os.environ.get('CI'):
                self.fail('Chrome не найден: проверка страницы в браузере обязательна в CI')
            self.skipTest('Chrome не найден')
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)/'index.html'
            build(site)
            page = site.read_text(encoding='utf-8')
            page = page.replace('<head>', '<head>' + SERVER, 1)
            end = page.rindex('</script>')
            site.write_text(page[:end] + PROBE + page[end:], encoding='utf-8')
            handler = functools.partial(Quiet, directory=directory)
            server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                for _ in range(3):
                    dom = check_live_site.dump_dom([chrome, '--headless=new', '--disable-gpu', '--no-sandbox',
                        '--virtual-time-budget=1200000', '--host-resolver-rules=MAP * 0.0.0.0, EXCLUDE 127.0.0.1',
                        '--dump-dom', f'http://127.0.0.1:{server.server_port}/index.html#key={KEY}'], 240)
                    if dom and 'id="patch-probe"' in dom:
                        break
            finally:
                server.shutdown()
                server.server_close()
        found = re.search(r'<pre id="patch-probe">(.*?)</pre>', dom or '', re.S)
        self.assertTrue(found, 'страница не отрисовалась')
        result = json.loads(html.unescape(found[1]))
        self.assertNotIn('error', result, result.get('error'))
        self.assertEqual(result['differences'], [], 'страница расходится с полной перерисовкой')
        self.assertGreater(result['steps'], 100)
        self.assertGreater(result['patches'], 20)
        self.assertGreater(result['unread'], 0)

        self.assertEqual(result['immediate'], {'pressed': 'true', 'saving': True, 'focus': True, 'scroll': True})
        simple = result['simple']
        self.assertEqual((simple['full'], simple['others'], simple['posts']), (0, 1, 1))
        self.assertEqual((simple['replaced'], simple['focus'], simple['scroll'], simple['count']),
                         (True, True, True, 'Хотят наши атлеты · 11'))
        self.assertEqual(result['disclosure'], {'full': 0, 'open': 'true'})
        self.assertEqual(result['filtered'], {'gone': True, 'full': True})
        self.assertTrue(result['bulk'])

        marks = result['marks']
        self.assertEqual(marks['page'], marks['server'])
        self.assertEqual(marks['shown'], sorted(int(mark.split(':')[0]) for mark in marks['server'] if ':хочу:' in mark))
        self.assertEqual((marks['pending'], marks['overlaps']), (0, 0))
        self.assertGreater(marks['posts'], 20)
        self.assertGreater(marks['failed'], 2)
        self.assertEqual(result['guest'], {'full': 0, 'changed': 1})


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


if __name__ == '__main__':
    unittest.main()
