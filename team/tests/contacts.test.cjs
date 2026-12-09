const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const assert=require('node:assert/strict'),{test}=require('node:test'),{harness}=require('./team-harness.cjs');
const clientCode=fs.readFileSync(path.join(__dirname,'../../work/contact_client.js'),'utf8');
function setup(){const h=harness();h.ctx.setupTeamContacts();return h;}
function payload(h,changes={}){
  const clientId=crypto.randomUUID();const t=JSON.parse(h.ctx.doGet({parameter:{action:'contact',clientId}}).getContent()).contactTicket;
  return {protocol:'team-marks-v1',action:'contact',requestId:crypto.randomUUID(),...t,
    data:{type:'Ошибка в календаре',message:'Проверьте дату этого старта',source:'https://example.org/race',contact:'answer@example.invalid',website:''},...changes};
}
test('гость пишет только в закрытый лист; ключ и членство не требуются, чтение не раскрывает текст',()=>{
  const h=setup(),p=payload(h);assert.equal(h.post(p).ok,true);
  const row=h.sheets.get('Обращения гостей').cells[1];assert.equal(row[6],'Новое');assert.equal(row[8],'');
  assert.equal(row[5],"'answer@example.invalid");assert.equal(h.sheets.get('Отметки').getLastRow(),1);
  assert.equal(h.sheets.get('Журнал').getLastRow(),1);assert.equal(h.state.fetches.length,0);
  assert.equal(JSON.stringify(h.read()).includes('answer@example.invalid'),false);
  assert.equal(JSON.stringify(h.read()).includes('Проверьте дату'),false);
  assert.equal(h.post({...p,key:'f'.repeat(64)}).error,'invalid_request');
  assert.equal(h.post({...p,action:'proposal'}).ok,false);
});
test('неизвестный ответ после записи: тот же запрос бесплатен даже после истечения билета и правок владельца',()=>{
  const h=setup(),p=payload(h);h.state.failFlush=()=>true;assert.equal(h.post(p).ok,false);
  const sheet=h.sheets.get('Обращения гостей');sheet.getRange(2,4).setValue('Проверенный текст');sheet.getRange(2,7).setValue('На проверке');
  h.state.now+=1900000;assert.equal(h.post(p).contact.duplicate,true);assert.equal(sheet.getLastRow(),2);
  assert.equal(sheet.cells[1][3],'Проверенный текст');assert.equal(sheet.cells[1][6],'На проверке');
  assert.equal(h.post({...p,data:{...p.data,message:'Изменение'}}).error,'request_conflict');
});
test('сервер проверяет билет, поля, ловушку и личные ссылки, без записи и утечки ошибок',()=>{
  const h=setup(),p=payload(h);
  for(const d of [{message:''},{message:'x'.repeat(2001)},{website:'spam'},{contact:42},{type:'Подмена'},
    {source:'https://example.org/#key=secret'},{source:'javascript:alert(1)'},{message:'bad\u0000'}])
    assert.equal(h.post({...p,data:{...p.data,...d}}).error,'invalid_contact');
  assert.equal(h.post({...p,proof:'f'.repeat(64)}).error,'invalid_request');
  assert.equal(h.post({...p,clientId:crypto.randomUUID()}).error,'invalid_request');
  h.state.now+=1800001;assert.equal(h.post(p).error,'contact_expired');
  assert.equal(h.sheets.get('Обращения гостей').getLastRow(),1);assert.equal(h.state.logs.length,0);
});
test('лимиты сохраняются без кэша: три обращения отправителя и тридцать суммарно в час',()=>{
  const h=setup(),p=payload(h);assert.equal(h.post(p).ok,true);
  for(let n=0;n<2;n++){h.cache.clear();assert.equal(h.post({...p,requestId:crypto.randomUUID()}).ok,true);}
  assert.equal(h.post({...p,requestId:crypto.randomUUID()}).error,'contact_limit');
  assert.equal(h.post(p).contact.duplicate,true);
  for(let n=3;n<30;n++)assert.equal(h.post(payload(h)).ok,true);
  assert.equal(h.post(payload(h)).error,'contact_limit');h.state.now+=3600000;assert.equal(h.post(payload(h)).ok,true);
});
test('подготовка не стирает обращения, формулы экранированы; отключение сохраняет повторы',()=>{
  const h=setup(),p=payload(h);p.data.message='=IMPORTXML("private")';p.data.contact='+123';h.post(p);
  const sheet=h.sheets.get('Обращения гостей');assert.equal(sheet.cells[1][3].startsWith("'="),true);
  h.ctx.setupTeamContacts();assert.equal(sheet.getLastRow(),2);assert.equal(sheet.protections.length,1);
  h.ctx.disableTeamContacts();assert.equal(h.post(p).contact.duplicate,true);
  assert.equal(h.post({...p,requestId:crypto.randomUUID()}).error,'contacts_not_configured');
});
test('публичный пакет исключает контакт, служебные поля и форматные вставки',()=>{
  const h=setup(),p=payload(h);p.data.message='Ошибка ``` @all <script>';h.post(p);
  const row=h.sheets.get('Обращения гостей').cells[1];row[7]='PRIVATE OWNER NOTE';
  const publicItem=h.ctx.teamContactPublic_(row);
  assert.equal(publicItem.body.includes('answer@example.invalid'),false);assert.equal(publicItem.body.includes('PRIVATE OWNER NOTE'),false);
  assert.equal(publicItem.body.includes(p.clientId),false);assert.equal(publicItem.body.includes('<script>'),false);
  assert.equal((publicItem.body.match(/```/g)||[]).length,2);
});
test('передача выполняется только после проверки; потерянный ответ не порождает второй Issue',()=>{
  const h=setup();vm.runInContext(fs.readFileSync(path.join(__dirname,'../apps_script/ProposalBridge.gs'),'utf8'),h.ctx);
  h.props.TEAM_GITHUB_REPO='owner/repo';h.props.TEAM_GITHUB_TOKEN='test-private-token';h.post(payload(h));
  const sheet=h.sheets.get('Обращения гостей');h.state.selection=sheet.getRange(2,1);
  const issues=[];let creates=0,lost=true;
  h.state.fetch=(url,options)=>{
    if(options.method==='post'){creates++;issues.push({number:1,html_url:'https://github.com/owner/repo/issues/1',user:{login:'owner'},...JSON.parse(options.payload)});if(lost)throw Error('lost-private-response');}
    return {getResponseCode:()=>200,getContentText:()=>JSON.stringify(options.method==='post'?issues[0]:issues)};
  };
  assert.throws(()=>h.ctx.forwardSelectedTeamContacts(),/нет обращений со статусом/);assert.equal(creates,0);assert.equal(sheet.cells[1][6],'Новое');
  sheet.getRange(2,7).setValue('К передаче');assert.throws(()=>h.ctx.forwardSelectedTeamContacts());assert.equal(creates,1);
  lost=false;h.ctx.forwardSelectedTeamContacts();assert.equal(creates,1);assert.equal(sheet.cells[1][6],'Передано');
  assert.equal(JSON.stringify(issues).includes('answer@example.invalid'),false);
});
test('передача читает выделение открытой таблицы, не переоткрывает её по ID',()=>{
  const h=setup();vm.runInContext(fs.readFileSync(path.join(__dirname,'../apps_script/ProposalBridge.gs'),'utf8'),h.ctx);
  h.props.TEAM_GITHUB_REPO='owner/repo';h.props.TEAM_GITHUB_TOKEN='test-private-token';h.post(payload(h));
  const sheet=h.sheets.get('Обращения гостей');sheet.getRange(2,7).setValue('К передаче');
  h.state.selection=sheet.getRange(2,7);let opened=0;
  const open=h.ctx.SpreadsheetApp.openById;
  h.ctx.SpreadsheetApp.openById=id=>{opened++;return {...open(id),getActiveRange:()=>null};};
  h.state.fetch=(url,options)=>({getResponseCode:()=>200,getContentText:()=>JSON.stringify(options.method==='post'?
    {number:1,html_url:'https://github.com/owner/repo/issues/1'}:[])});
  assert.match(h.ctx.forwardSelectedTeamContacts(),/Передано обращений: 1/);
  assert.equal(opened,0);assert.equal(sheet.cells[1][6],'Передано');
});
test('неверное выделение даёт точную подсказку без запросов GitHub или изменения строк',()=>{
  const h=setup();vm.runInContext(fs.readFileSync(path.join(__dirname,'../apps_script/ProposalBridge.gs'),'utf8'),h.ctx);
  h.post(payload(h));const sheet=h.sheets.get('Обращения гостей');
  for(const [selection,message] of [[null,/нажмите любую ячейку/],
    [h.sheets.get('Участники').getRange(2,1),/Откройте лист/],
    [sheet.getRange(1,7),/попал заголовок/],
    [sheet.getRange(2,7,11),/больше 10 строк/],
    [sheet.getRange(2,7),/Установите его в столбце G/]]) {
    h.state.selection=selection;assert.throws(()=>h.ctx.forwardSelectedTeamContacts(),message);
  }
  const active=h.ctx.SpreadsheetApp.getActiveSpreadsheet;
  h.ctx.SpreadsheetApp.getActiveSpreadsheet=()=>null;
  assert.throws(()=>h.ctx.forwardSelectedTeamContacts(),/Откройте рабочую таблицу/);
  h.ctx.SpreadsheetApp.getActiveSpreadsheet=()=>({...active(),getId:()=> 'other-book'});
  assert.throws(()=>h.ctx.forwardSelectedTeamContacts(),/Откройте рабочую таблицу/);
  assert.equal(h.state.fetches.length,0);assert.equal(sheet.cells[1][6],'Новое');assert.equal(sheet.cells[1][8],'');
});
function fixture(){
  const h=setup(),calls=[];let lost=false,wait=null;
  const ctx=vm.createContext({crypto,URL,AbortController,setTimeout,clearTimeout});vm.runInContext(clientCode+'\nglobalThis.api=GuestContact;',ctx);
  const client=ctx.api.create({endpoint:'https://script.google.com/macros/s/test/exec',fetch:async(url,init)=>{
    calls.push({url,init});const p=new URL(url).searchParams;
    const result=init.method==='GET'?JSON.parse(h.ctx.doGet({parameter:{action:p.get('action'),clientId:p.get('clientId')}}).getContent()):h.post(JSON.parse(init.body));
    if(init.method==='POST'&&wait)await wait;if(init.method==='POST'&&lost)throw Error('lost');
    return {ok:true,json:async()=>result};}});
  return {h,calls,client,set lost(v){lost=v;},set wait(v){wait=v;}};
}
const data=()=>({type:'Идея улучшения',message:'Добавьте полезный фильтр',source:'',contact:'',website:''});
test('клиент без входа: повтор того же тела после потери ответа, без автоматической повторной отправки',async()=>{
  const f=fixture();f.lost=true;assert.equal(await f.client.send(data()),false);assert.equal(f.client.state().retryable,true);
  assert.equal(f.calls.length,2);const body=f.calls[1].init.body;
  assert.equal(await f.client.send(data()),false);assert.equal(f.calls.length,2);
  f.lost=false;assert.equal(await f.client.send(null,{retry:true}),true);assert.equal(f.calls[2].init.body,body);
  assert.equal(f.h.sheets.get('Обращения гостей').getLastRow(),2);
  assert.equal(f.client.state().status,'success');assert.equal(JSON.stringify(f.client.state()).includes('Добавьте полезный'),false);
  assert.equal(f.calls.every(c=>!c.url.includes('key=')&&!c.init.body?.includes('"key"')),true);
});
test('двойное нажатие не отправляет два обращения; невалидная форма не обращается к сети',async()=>{
  const f=fixture();assert.equal(await f.client.send({...data(),source:'https://example.org/#key=private'}),false);assert.equal(f.calls.length,0);
  let done;f.wait=new Promise(r=>done=r);const first=f.client.send(data());
  await new Promise(r=>setImmediate(r));assert.equal(await f.client.send(data()),false);done();assert.equal(await first,true);
  assert.equal(f.h.sheets.get('Обращения гостей').getLastRow(),2);
});
