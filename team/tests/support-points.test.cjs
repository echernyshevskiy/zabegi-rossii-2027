const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const assert=require('node:assert/strict'),{test}=require('node:test');
const {harness}=require('./team-harness.cjs');
const root=path.join(__dirname,'../..'),plain=value=>JSON.parse(JSON.stringify(value));
const client=vm.createContext({URL,AbortController,setTimeout,clearTimeout});
vm.runInContext(fs.readFileSync(path.join(root,'work/team_activity.js'),'utf8')+'\nglobalThis.api=TeamRead;',client);
const row=(race=900001,distance='',active='да')=>[race,distance,'<img src=x onerror=alert(1)>','10–12','Вода','Чат команды',active];
function points(h,rows){h.sheets.get('Точки поддержки').getRange(2,1,rows.length,7).setValues(rows);h.ctx.teamInvalidate_();}
test('точки: числовые номера и выбор по названию; несовпавшая дистанция и неактивная точка скрыты',()=>{
  const h=harness();points(h,[row(),row('900001 · Старт','900001 / 11 · Старт · 10 км'),row('900001 · Старт','2 / 11 · Другой'),row(900001,12,'нет'),row('плохой номер'),row(900001,'ошибка')]);
  assert.deepEqual(h.read().supportPoints,[{raceId:900001,distanceId:null},{raceId:900001,distanceId:11}]);
});
test('точки: гостю только признаки; участнику подробности; выключение публичности не раскрывает тёплый кэш',()=>{
  const h=harness(),key=h.add(1);points(h,[row()]);
  const guest=h.read();assert.equal(JSON.stringify(guest).includes('Чат команды'),false);
  const member=h.read(key);assert.equal(member.supportPoints[0].contact,'Чат команды');
  h.props.TEAM_PUBLIC_SUPPORT_DETAILS='да';assert.equal(h.read().supportPoints[0].place,row()[2]);
  delete h.props.TEAM_PUBLIC_SUPPORT_DETAILS;assert.equal(h.read().supportPoints[0].place,undefined);
  assert.equal(h.read('f'.repeat(64)).error,'invalid_key');
});
test('точки: правка листа сбрасывает кэш, ручное обновление тоже; записи участника не редактируют точки',()=>{
  const h=harness(),key=h.add(1);points(h,[row()]);h.read();
  const sheet=h.sheets.get('Точки поддержки');sheet.getRange(2,7).setValue('нет');h.ctx.onEdit({range:sheet.getRange(2,7)});
  assert.deepEqual(h.read().supportPoints,[]);sheet.getRange(2,7).setValue('да');h.ctx.refreshTeamSummary();assert.equal(h.read().supportPoints.length,1);
  const before=JSON.stringify(sheet.cells);assert.equal(h.post({...h.make(key),supportPoints:[]}).error,'invalid_request');
  assert.equal(h.post({protocol:'team-marks-v1',key,action:'support',data:[]}).error,'invalid_request');assert.equal(JSON.stringify(sheet.cells),before);
});
test('списки владельца: содержат названия, связаны с диапазонами; повтор не меняет точки и отметки',()=>{
  const h=harness();points(h,[row()]);const before=JSON.stringify(h.sheets.get('Точки поддержки').cells);
  h.ctx.setupTeamSupportPoints();h.ctx.setupTeamSupportPoints();
  const list=h.sheets.get('Каталог для точек');assert.match(list.cells[1][0],/^900001 · /);assert.match(list.cells[1][1],/^900001 \/ 11 · /);
  assert.equal(list.protections.length,1);assert.equal(list.protections[0].open.length,0);
  const validation=h.sheets.get('Точки поддержки').validations.filter(v=>v.col===1).at(-1);
  assert.equal(validation.value.range.sheet,list);assert.equal(validation.value.allowInvalid,true);
  assert.equal(JSON.stringify(h.sheets.get('Точки поддержки').cells),before);
});
test('списки владельца: меню качает свежий каталог даже сразу после чужой попытки; большой каталог кэшируется',()=>{
  const h=harness();h.props.TEAM_MODE='live';
  const races=Array.from({length:260},(_,i)=>({id:i+1,name:'Забег номер '+(i+1)+' — длинное название для объёма',distances:[{id:1,name:'42,2 км'},{id:2,name:'21,1 км'},{id:3,name:'10 км'}]}));
  const text=JSON.stringify({version:1,races});assert.ok(text.length>30000);
  h.state.fetch=()=>({getResponseCode:()=>200,getContentText:()=>text});
  h.props.TEAM_CATALOG_SOURCE=h.ctx.teamHash_(h.ctx.teamConfig_().catalogUrl,'catalog');h.props.TEAM_CATALOG_ATTEMPT_AT=String(h.state.now);
  assert.equal(h.ctx.teamCatalog_(h.ctx.teamConfig_(),h.state.now),null);  // обычный запрос ждёт час
  h.ctx.setupTeamSupportPoints();
  const list=h.sheets.get('Каталог для точек');assert.match(list.cells[260][0],/^260 · /);
  const fetches=h.state.fetches.length;assert.ok(h.ctx.teamCatalog_(h.ctx.teamConfig_(),h.state.now));assert.equal(h.state.fetches.length,fetches);
});
test('списки владельца: ошибка загрузки live-каталога сохраняет прежний список и точки',()=>{
  const h=harness();h.ctx.setupTeamSupportPoints();const before=JSON.stringify(h.sheets.get('Каталог для точек').cells);h.props.TEAM_MODE='live';
  assert.throws(()=>h.ctx.setupTeamSupportPoints(),/Каталог сейчас недоступен/);
  assert.equal(JSON.stringify(h.sheets.get('Каталог для точек').cells),before);assert.equal(h.state.fetches.length,1);
});
test('переходник проверяет структуру точек, сохраняет текст и не создаёт HTML',()=>{
  const h=harness(),key=h.add(1);points(h,[row()]);
  const member=client.api.normalize(h.read(key),true);assert.equal(member.supportPoints[0].place,row()[2]);
  assert.deepEqual(plain(client.api.normalize(h.read(),false).supportPoints),[{raceId:900001,distanceId:null}]);
  for(const bad of [[{raceId:0,distanceId:null}],[{raceId:1,distanceId:'2'}],[{raceId:1,distanceId:null,place:42}],{}]) {
    assert.throws(()=>client.api.normalize({...h.read(),supportPoints:bad},false));
  }
});
function pageContext(){
  const ctx=vm.createContext({teamConfig:{endpoint:'test'},teamReadState:{phase:'ready',snapshot:{supportPoints:[]}},quickFilters:new Set(['supportPoint']),
    distanceIsFiltered:()=>true,matchesDistance:km=>km===10});
  vm.runInContext(fs.readFileSync(path.join(root,'work/team_support.js'),'utf8'),ctx);
  const planning=fs.readFileSync(path.join(root,'work/planning.js'),'utf8');
  for(const name of ['hasSupportPoint','matchesSelectedCourse','supportPointMatches','supportPointEmptyMessage','filterEmptyMessage']){
    vm.runInContext(planning.match(new RegExp('function '+name+'\\([^]*?(?=\\nfunction |$)'))[0],ctx);
  }
  ctx.race={id:1,detail:{supportPoint:true,slots:[{id:1,km:10,supportPoint:true},{id:2,km:42}]}};ctx.races=[ctx.race];return ctx;
}
test('один источник: подключённая пустая таблица отменяет статические флаги; отключённая конфигурация возвращает их',()=>{
  const c=pageContext();assert.equal(vm.runInContext('hasSupportPoint(race)',c),false);
  c.teamConfig=null;assert.equal(vm.runInContext('hasSupportPoint(race)',c),true);
});
test('точка только на одной дистанции; общая точка подходит всем; неизвестные дистанции не отмечают забег',()=>{
  const c=pageContext();c.teamReadState.snapshot.supportPoints=[{raceId:1,distanceId:2}];
  assert.equal(vm.runInContext('hasSupportPoint(race)',c),true);assert.equal(vm.runInContext('supportPointMatches(race)',c),false);
  assert.equal(vm.runInContext('distanceHasSupportPoint(race,race.detail.slots[0])',c),false);
  assert.equal(vm.runInContext('distanceHasSupportPoint(race,race.detail.slots[1])',c),true);
  c.teamReadState.snapshot.supportPoints=[{raceId:1,distanceId:null}];assert.equal(vm.runInContext('supportPointMatches(race)',c),true);
  c.teamReadState.snapshot.supportPoints=[{raceId:1,distanceId:999}];assert.equal(vm.runInContext('hasSupportPoint(race)',c),false);
});
test('сбой чтения объясняется как недоступность, а успешная пустая таблица — как отсутствие точек',()=>{
  const c=pageContext();assert.equal(vm.runInContext('supportPointEmptyMessage()',c),'Точки поддержки пока не отмечены.');
  c.teamReadState={phase:'unavailable',snapshot:null};assert.equal(vm.runInContext('filterEmptyMessage()',c),'Данные о точках поддержки временно недоступны');
});
test('списки владельца: кнопка ставит одно ежедневное обновление; оно подхватывает новые старты без кнопки',()=>{
  const h=harness();h.props.TEAM_MODE='live';let races=[{id:1,name:'Первый',distances:[{id:1,name:'10 км'}]}];
  h.state.fetch=()=>({getResponseCode:()=>200,getContentText:()=>JSON.stringify({version:1,races})});
  h.ctx.setupTeamSupportPoints();h.ctx.setupTeamSupportPoints();
  const daily=h.triggers.filter(t=>t.getHandlerFunction()==='refreshTeamSupportPointsDaily');
  assert.equal(daily.length,1);assert.equal(daily[0].hour,6);assert.equal(daily[0].days,1);assert.equal(daily[0].timezone,'Europe/Moscow');
  races=[...races,{id:2,name:'Новый',distances:[{id:1,name:'21,1 км'}]}];
  h.ctx.refreshTeamSupportPointsDaily();
  const list=h.sheets.get('Каталог для точек');assert.equal(list.cells[2][0],'2 · Новый');assert.equal(list.cells[2][1],'2 / 1 · Новый · 21,1 км');
});
test('списки владельца: ежедневное обновление при недоступном каталоге молча оставляет прежние списки',()=>{
  const h=harness();h.ctx.setupTeamSupportPoints();const before=JSON.stringify(h.sheets.get('Каталог для точек').cells);
  h.props.TEAM_MODE='live';h.state.fetch=()=>({getResponseCode:()=>503,getContentText:()=>''});
  assert.doesNotThrow(()=>h.ctx.refreshTeamSupportPointsDaily());
  assert.equal(JSON.stringify(h.sheets.get('Каталог для точек').cells),before);
});
