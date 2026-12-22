const assert=require('node:assert/strict'),{test}=require('node:test');
const {harness}=require('./team-harness.cjs');
const stamp=text=>Date.parse(text);
const NOW=stamp('2026-12-19T09:00:00Z'); // суббота
const person=(id,added='2026-12-15T09:00:00Z',status='да')=>({id,status,added:stamp(added)});
const entry=(participantId,at,more={})=>({requestId:'r'+Math.random(),participantId,at:stamp(at),status:'готово',changed:true,
  raceId:1,kind:'хочу',distanceId:null,state:'поставить',...more});
const mark=(participantId,more={})=>({participantId,raceId:1,kind:'хочу',distanceId:null,updatedAt:stamp('2026-12-15T10:00:00Z'),...more});
const catalog={version:1,races:[{id:1,name:'Весенний',distances:[{id:1,name:'10 км'}]},{id:2,name:'=ОСЕННИЙ',distances:[]}]};
const facets={version:1,races:{1:[4,'Москва','A'],2:[9,'Казань','M']}};
const input=(more={})=>({people:[],marks:[],journal:[],catalog,facets,proposals:null,contacts:null,now:NOW,...more});
const compute=(h,more)=>h.plain(h.ctx.teamStatsCompute_(input(more)));
const sheetText=sheet=>sheet.cells.map(row=>(row||[]).join(' | ')).join('\n');

test('статистика: пустые данные дают нули, прочерки и заготовки для графиков',()=>{
  const h=harness(),s=compute(h);
  assert.deepEqual(s.people,{total:0,enabled:0,pending:0,disabled:0,silent:0});
  assert.equal(s.activity.changes,0);assert.equal(s.daily.length,30);assert.equal(s.weekly.length,12);
  assert.deepEqual([s.topWant,s.topRun,s.together],[[],[],[]]);
  const layout=h.plain(h.ctx.teamStatsLayout_(s));
  assert.equal(layout.charts.length,7);assert.deepEqual(s.topInterest,[]);
  assert.ok(layout.charts.every(c=>c.size>=2));
  assert.ok(layout.rows.every(row=>row.length===4&&!row.some(v=>v===null||Number.isNaN(v))));
  assert.ok(layout.rows.some(row=>row[0]==='Доступ включён'&&row[3]==='—'));
});
test('статистика: сутки и недели считаются по Москве',()=>{
  const h=harness(),s=compute(h,{people:[person(1,'2026-12-13T20:59:00Z'),person(2,'2026-12-13T21:00:00Z')],
    journal:[entry(1,'2026-12-13T20:59:00Z'),entry(2,'2026-12-13T21:00:00Z'),entry(1,'2026-12-12T21:00:00Z')]});
  const [previous,current]=s.weekly.slice(-2);
  assert.deepEqual([previous.label,previous.changes,previous.joined],['с 07.12',2,1]);
  assert.deepEqual([current.label,current.changes,current.joined],['с 14.12',1,1]);
  assert.deepEqual(s.daily.filter(d=>d.changes).map(d=>[d.label,d.changes]),[['13.12',2],['14.12',1]]);
  // 7 дней по Москве: 13–19 декабря.
  assert.equal(s.activity.changes7,3);
  assert.equal(compute(h,{people:[person(1)],journal:[entry(1,'2026-12-12T20:59:00Z')]}).activity.changes7,0);
});
test('статистика: учитываются только готовые фактические изменения известных участников',()=>{
  const h=harness(),s=compute(h,{people:[person(1),person(2)],journal:[entry(1,'2026-12-18T09:00:00Z'),
    entry(2,'2026-12-18T09:00:00Z',{changed:false}),entry(2,'2026-12-18T09:00:00Z',{status:'ожидает'}),entry(99,'2026-12-18T09:00:00Z')]});
  assert.equal(s.activity.changes,1);assert.equal(s.activity.people,1);assert.equal(s.people.silent,1);
});
test('статистика: вернувшимся считается изменение в другой московский день',()=>{
  const h=harness(),s=compute(h,{people:[person(1),person(2)],journal:[
    entry(1,'2026-12-17T20:59:00Z'),entry(1,'2026-12-17T21:00:00Z'),
    entry(2,'2026-12-17T21:00:00Z'),entry(2,'2026-12-18T20:59:00Z')]});
  assert.equal(s.activity.returned,1);assert.equal(s.activity.people,2);
});
test('статистика: переход от «Хочу» к покупке, снятия, топы и разрезы; забег вне каталога не теряется',()=>{
  const h=harness(),s=compute(h,{people:[person(1),person(2),person(3,undefined,'нет'),person(4,undefined,'ожидает')],
    marks:[mark(1),mark(1,{kind:'купил',distanceId:1,updatedAt:stamp('2026-12-16T10:00:00Z')}),
      mark(1,{kind:'купил',distanceId:2,updatedAt:stamp('2026-12-17T10:00:00Z')}),mark(2),mark(3,{raceId:2}),mark(2,{raceId:777}),
      mark(99,{raceId:2})],
    journal:[entry(3,'2026-12-18T10:00:00Z',{raceId:2,state:'снять'})]});
  assert.deepEqual([s.marks.want,s.marks.wantOnly,s.marks.wantBought,s.marks.run,s.marks.runDistances],[4,3,1,1,2]);
  assert.deepEqual([s.marks.converted,s.marks.everWanted,s.marks.removedWant,s.marks.removedRun],[1,3,1,0]);
  assert.deepEqual(s.together.map(r=>[r.name,r.want,r.run]),[['Весенний',1,1]]);
  assert.ok(s.topWant.some(r=>r.name==='Забег № 777 (нет в календаре)'));
  assert.deepEqual(s.months.filter(g=>g.want+g.run).map(g=>[g.name,g.want,g.run]),[['Апрель',1,1],['Сентябрь',1,0],['Нет данных о забеге',1,0]]);
  assert.deepEqual(s.kinds.filter(g=>g.want+g.run).map(g=>g.name),['Асфальт','Горный трейл','Нет данных о забеге']);
  assert.deepEqual(s.regions.map(g=>g.name),['Москва','Казань','Нет данных о забеге']);
  // Покупка раньше «Хочу» переходом не считается.
  const reverse=compute(h,{people:[person(1)],marks:[mark(1),mark(1,{kind:'купил',distanceId:1,updatedAt:stamp('2026-12-14T10:00:00Z')})]});
  assert.equal(reverse.marks.converted,0);
});
test('статистика: заявки и обращения по статусам; отсутствующий лист — не ошибка; чужой текст статуса не выводится',()=>{
  const h=harness(),s=compute(h,{proposals:['Новое','Добавлено','На проверке','секрет +79990000000'],contacts:null});
  assert.deepEqual([s.queues[0].data.total,s.queues[0].data.open],[4,3]);
  assert.equal(s.queues[1].data,null);
  assert.equal(JSON.stringify(s).includes('секрет'),false);
});
test('статистика: топ по «Хочу» или покупке считает человека один раз, сортирует и ограничивает десятью',()=>{
  const h=harness(),s=compute(h,{people:[person(1),person(2),person(3)],marks:[
    mark(1),mark(1,{kind:'купил',distanceId:1}),mark(1,{kind:'купил',distanceId:2}), // лайк и две дистанции — один человек
    mark(2),mark(3,{kind:'купил',distanceId:1}),mark(2,{raceId:2})]});
  assert.deepEqual(s.topInterest.map(r=>[r.name,r.want,r.run]),[['Весенний',1,2],['=ОСЕННИЙ',1,0]]);
  assert.deepEqual(s.topWant.map(r=>[r.name,r.want]),[['=ОСЕННИЙ',1],['Весенний',1]]); // прежний топ не изменился
  const many=[],ids=[];for(let id=1;id<=12;id++){ids.push(person(id));many.push(mark(id,{raceId:100+id}));}
  const big=compute(h,{people:ids,marks:[...many,mark(1,{raceId:112})]});
  assert.equal(big.topInterest.length,10);assert.equal(big.topInterest[0].id,112);
  const layout=h.plain(h.ctx.teamStatsLayout_(big));
  const at=layout.rows.findIndex(r=>r[0]==='Топ-10 по «Хочу» или покупке');
  assert.deepEqual(layout.rows[at+1],['Забег','Всего участников','Хотят','Купили']);
  assert.deepEqual(layout.rows[at+2].slice(1),[2,2,0]);
});
test('статистика: семь графиков в нужном порядке, ничего не потеряно и не накладывается',()=>{
  const h=harness(),layout=h.plain(h.ctx.teamStatsLayout_(compute(h)));
  assert.deepEqual(layout.charts.map(c=>c.title),['Изменения отметок по дням','Активные и новые участники по неделям',
    'Топ-10 забегов по «Хочу» или покупке, участников','Топ-10 забегов по «Хочу пробежать», участников',
    'Топ-10 забегов по купленным слотам, участников','Отметки по месяцам забегов','Отметки по типу трассы']);
  h.ctx.teamStatsRender_(h.book,layout);
  const rows=h.sheets.get('Статистика').charts.map(c=>c.position?.row).filter(Boolean);
  assert.equal(new Set(rows).size,rows.length);
});
test('статистика: лист строится по таблице без ников и текстов, исходные листы не меняются, повтор не плодит графики',()=>{
  const h=harness(),key=h.add(1,'СекретныйНик');h.add(2);
  h.state.now=stamp('2026-12-17T09:00:00Z');h.post(h.make(key));
  h.state.now=stamp('2026-12-18T09:00:00Z');h.post(h.make(key,{kind:'купил',distanceId:11}));
  h.ctx.setupTeamProposals();h.sheets.get('Предложения забегов').getRange(2,1,1,13)
    .setValues([['id','',1,'СекретныйНик','Секретный забег','город','2027','https://x.example','Трейл','контакт','Новое','комментарий','x']]);
  const before=()=>JSON.stringify([...h.sheets.values()].filter(s=>s.name!=='Статистика').map(s=>s.cells));
  const source=before();h.state.ui=true;
  h.state.now=NOW;h.ctx.refreshTeamStats();h.ctx.refreshTeamStats();
  const sheet=h.sheets.get('Статистика'),text=sheetText(sheet);
  assert.equal(sheet.charts.length,7);assert.equal(sheet.protections.length,1);assert.equal(before(),source);
  assert.equal(h.sheets.has('Обращения гостей'),false);
  for(const secret of ['СекретныйНик','Секретный забег','контакт','комментарий',h.sheets.get('Участники').cells[1][2],key])assert.equal(text.includes(secret),false);
  assert.match(text,/Обновлено \(по Москве\) \| 19\.12\.2026 12:00/);
  assert.match(text,/Участники, перешедшие от «Хочу» к покупке \| 1 \| 1 \| 100 %/);
  assert.match(text,/Ни разу не поставили отметку \| 1 \| 2 \| 50 %/);
  assert.match(text,/Ещё не разобрано \| 1/);
  assert.match(text,/Листа нет/);
  for(const chart of sheet.charts){
    const head=sheet.cells[chart.ranges[0].row-1];
    assert.ok(['Забег','Месяц','Тип трассы','День','Неделя'].includes(head[0]));
    assert.ok(chart.ranges.every(r=>r.row===chart.ranges[0].row&&r.rows===chart.ranges[0].rows));
  }
  assert.equal(JSON.stringify(h.read()).includes('Статистика'),false);
});
test('статистика: название, похожее на формулу, записывается текстом',()=>{
  const h=harness();
  h.ctx.teamStatsRender_(h.book,h.ctx.teamStatsLayout_(h.ctx.teamStatsCompute_(input({people:[person(1)],marks:[mark(1,{raceId:2})]}))));
  assert.ok(h.sheets.get('Статистика').cells.some(row=>row[0]==="'=ОСЕННИЙ"));
});
test('статистика: быстрый режим учитывает ещё не перенесённые отметки и не берёт общую блокировку',()=>{
  const h=harness(),key=h.add(1);h.ctx.enableTeamFastStore();h.state.now+=1000;h.post(h.make(key));
  assert.equal(h.sheets.get('Отметки').cells.length,1);
  h.state.busy=true;h.state.ui=true;h.ctx.refreshTeamStats();
  assert.match(h.state.alerts.at(-1),/обновлена/);
  const text=sheetText(h.sheets.get('Статистика'));
  assert.match(text,/«Хочу пробежать» без покупки \| 1/);assert.match(text,/Изменений отметок за всё время \| 1/);
  // После переноса та же запись журнала не считается дважды.
  h.state.busy=false;h.ctx.syncTeamFastStore();h.ctx.refreshTeamStats();
  assert.match(sheetText(h.sheets.get('Статистика')),/Изменений отметок за всё время \| 1/);
});
test('статистика: каталог сайта и сведения о забегах; сбой загрузки не останавливает расчёт и не трогает паузу каталога',()=>{
  const h=harness();h.add(1);h.props.TEAM_MODE='live';
  h.state.fetch=url=>({getResponseCode:()=>200,getContentText:()=>JSON.stringify(url.endsWith('/race-facets.json')?facets:catalog)});
  h.sheets.get('Отметки').getRange(2,1,1,5).setValues([[1,1,'хочу','',new Date(NOW)]]);
  h.ctx.refreshTeamStats();
  let text=sheetText(h.sheets.get('Статистика'));
  assert.match(text,/Весенний \| 1/);assert.match(text,/Апрель \| 1 \| 0/);assert.equal(text.includes('Внимание'),false);
  h.state.fetch=()=>{throw Error('сеть');};h.ctx.refreshTeamStats();
  text=sheetText(h.sheets.get('Статистика'));
  assert.match(text,/Внимание: каталог/);assert.match(text,/Забег № 1 \| 1/);
  assert.equal(h.props.TEAM_CATALOG_ATTEMPT_AT,undefined);
});
test('статистика: отсутствующий лист, чужой лист и занятость дают понятное сообщение и не портят прежние данные',()=>{
  const h=harness();h.state.ui=true;h.ctx.refreshTeamStats();
  const kept=JSON.stringify(h.sheets.get('Статистика').cells),journal=h.sheets.get('Журнал');
  h.sheets.delete('Журнал');
  assert.match(h.ctx.refreshTeamStats(),/Не найден нужный лист/);
  assert.equal(JSON.stringify(h.sheets.get('Статистика').cells),kept);
  h.ctx.refreshTeamStatsDaily();h.sheets.set('Журнал',journal);
  h.state.documentBusy=true;assert.match(h.ctx.refreshTeamStats(),/уже обновляется/);h.state.documentBusy=false;
  h.sheets.get('Статистика').cells=[['Мои записи']];
  assert.match(h.ctx.refreshTeamStats(),/занят другими данными/);
  assert.deepEqual(h.sheets.get('Статистика').cells,[['Мои записи']]);
});
test('статистика: пункты меню есть, ежедневный триггер один и выключается, чужие триггеры остаются',()=>{
  const h=harness();h.state.ui=true;h.ctx.onOpen();
  const menu=new Map(h.state.menu);
  assert.equal(menu.get('Обновить статистику'),'refreshTeamStats');
  assert.equal(menu.get('Включить ежедневное обновление статистики'),'enableTeamStatsDaily');
  h.ctx.teamSupportTrigger_();h.ctx.enableTeamStatsDaily();h.ctx.enableTeamStatsDaily();
  const names=()=>h.triggers.map(t=>t.getHandlerFunction()).sort();
  assert.deepEqual(names(),['refreshTeamStatsDaily','refreshTeamSupportPointsDaily']);
  h.ctx.disableTeamStatsDaily();assert.deepEqual(names(),['refreshTeamSupportPointsDaily']);
});
