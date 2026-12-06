const assert=require('node:assert/strict'),{test}=require('node:test');
const {harness}=require('./team-harness.cjs');
const dates=['1','2026-12-10','2026-12-11','900001','1,2,3'];
const stamp=text=>Date.parse(text);
const entry=(participantId,at,more={})=>({participantId,at:stamp(at),status:'готово',changed:true,raceId:900001,state:'поставить',...more});
test('пилот: повтор подготовки сохраняет период, опрос и данные остальных листов; исходных ключей нет',()=>{
  const h=harness();h.add(1);const before=JSON.stringify([...h.sheets.values()].map(s=>s.cells));h.ctx.setupTeamPilot();
  const sheet=h.sheets.get('Пилот команды');sheet.getRange(2,2,5,1).setValues(dates.map(v=>[v]));sheet.getRange(14,2).setValue(2);
  h.ctx.setupTeamPilot();assert.equal(sheet.cells[13][1],2);assert.equal(sheet.cells[2][1],dates[1]);assert.equal(sheet.protections.length,1);
  assert.equal(JSON.stringify([...h.sheets.values()].filter(s=>s.name!=='Пилот команды').map(s=>s.cells)),before);
  assert.equal(h.state.logs.length,0);
});
test('пилот: период, 3–5 участников и один старт проверяются; для всей команды нужны 21–28 дней',()=>{
  const h=harness();assert.equal(h.ctx.teamPilotSettings_(dates).ids.length,3);
  for(const value of [['1','2026-02-30',...dates.slice(2)],['1','2026-12-12',...dates.slice(2)],
    [...dates.slice(0,4),'1,2'],[...dates.slice(0,4),'1,2,2'],[...dates.slice(0,3),'0',dates[4]],
    ['2','2026-12-01','2026-12-21','900001',''],['2','2026-12-01','2026-12-21','','1,2,3'],
    ['2','2026-12-01','2026-12-20','',''],['2','2026-12-01','2026-12-29','','']])assert.throws(()=>h.ctx.teamPilotSettings_(value));
  for(const end of ['2026-12-21','2026-12-28'])assert.equal(h.ctx.teamPilotSettings_(['2','2026-12-01',end,'','']).raceId,null);
});
test('пилот: первые и вернувшиеся различаются по московскому дню; повторы, чужие старты, участники и незавершённые записи исключены',()=>{
  const h=harness(),settings=h.ctx.teamPilotSettings_(dates);
  const rows=[entry(1,'2026-12-10T20:59:00Z'),entry(1,'2026-12-10T21:01:00Z',{state:'снять'}),
    entry(2,'2026-12-10T09:00:00Z'),entry(2,'2026-12-10T10:00:00Z',{state:'снять'}),
    entry(3,'2026-12-10T10:00:00Z',{changed:false}),entry(3,'2026-12-10T10:00:00Z',{status:'ожидает'}),
    entry(4,'2026-12-10T10:00:00Z'),entry(3,'2026-12-10T10:00:00Z',{raceId:123}),
    entry(3,'2026-12-09T20:59:00Z'),entry(3,'2026-12-11T21:00:00Z')];
  assert.deepEqual(h.plain(h.ctx.teamPilotSignals_(settings,rows)),{first:2,returned:1,changes:4});
});
test('пилот: отчёт читается из журнала, обновляет только результаты и сохраняет опрос; неизвестная группа не затирает результат',()=>{
  const h=harness(),key=h.add(1);h.add(2);h.add(3);h.ctx.setupTeamPilot();const sheet=h.sheets.get('Пилот команды');
  sheet.getRange(2,2,5,1).setValues(dates.map(v=>[v]));sheet.getRange(18,2).setValue('Замечание команды');
  h.state.now=stamp('2026-12-10T10:00:00Z');const p=h.make(key);h.post(p);h.post(p);
  h.state.now=stamp('2026-12-11T10:00:00Z');h.post(h.make(key,{state:'снять'}));
  const before=JSON.stringify(h.sheets.get('Журнал').cells);h.ctx.refreshTeamPilotReport();
  assert.deepEqual(sheet.cells.slice(7,11).map(r=>r[1]),[3,1,1,2]);assert.equal(sheet.cells[17][1],'Замечание команды');
  assert.equal(JSON.stringify(h.sheets.get('Журнал').cells),before);sheet.getRange(6,2).setValue('1,2,999');
  assert.throws(()=>h.ctx.refreshTeamPilotReport(),/неизвестный номер/);assert.equal(sheet.cells[8][1],1);
});
test('пилот: шаг 2 считает разные старты всей команды, но опрос не придумывает; API не выдаёт и не изменяет лист пилота',()=>{
  const h=harness(),key=h.add(1);h.ctx.setupTeamPilot();const sheet=h.sheets.get('Пилот команды');
  sheet.getRange(2,2,5,1).setValues(['2','2026-12-01','2026-12-21','',''].map(v=>[v]));h.ctx.refreshTeamPilotReport();
  assert.equal(sheet.cells[13][1],0);assert.equal(sheet.cells[16][1],0);
  const settings=h.ctx.teamPilotSettings_(['2','2026-12-01','2026-12-21','','']);
  assert.equal(h.ctx.teamPilotSignals_(settings,[entry(1,'2026-12-10T10:00:00Z',{raceId:111}),entry(2,'2026-12-11T10:00:00Z',{raceId:222})]).first,2);
  assert.equal(JSON.stringify(h.read()).includes('Пилот команды'),false);
  assert.equal(h.post({protocol:'team-marks-v1',action:'pilot',key}).error,'invalid_request');
});
