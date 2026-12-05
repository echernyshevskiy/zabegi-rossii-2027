const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const assert=require('node:assert/strict');const {test}=require('node:test');const {harness}=require('./team-harness.cjs');
const root=path.join(__dirname,'../..'),ctx=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto});
vm.runInContext(fs.readFileSync(path.join(root,'work/team_activity.js'),'utf8')+'\nglobalThis.api=TeamRead;',ctx);
const data=()=>({name:'Тестовый забег',place:'Москва, парк',date:'май 2027',source:'https://example.com/race',type:'Уточняется',details:''});
const proposal=(h,key,changes={})=>({protocol:'team-marks-v1',key,action:'proposal',requestId:crypto.randomUUID(),data:data(),...changes});
test('заявка только в отдельном листе; ник и автор определяются ключом; гость не получает заявки',()=>{
  const h=harness(),a=h.add(1,'Ник А'),b=h.add(2,'Ник Б');const p=proposal(h,a);
  const reply=h.post(p);assert.equal(reply.ok,true);assert.equal(reply.proposal.requestId,p.requestId);
  const row=h.sheets.get('Предложения забегов').cells[1];assert.equal(row[2],1);assert.equal(row[3],"'Ник А");assert.equal(row[10],'Новое');
  assert.equal(h.ctx.teamMarks_(h.book).length,0);assert.equal(h.ctx.teamJournal_(h.book).length,0);
  assert.equal(JSON.stringify(h.read()).includes('Тестовый забег'),false);assert.equal(JSON.stringify(reply).includes('Ник'),false);
  for(const bad of [{...p,participantId:2},{...p,data:{...p.data,status:'Добавлено'}},{...p,data:{...p.data,nick:'Ник Б'}}]) assert.equal(h.post(bad).ok,false);
  assert.equal(h.post(proposal(h,b)).ok,true);assert.equal(h.sheets.get('Предложения забегов').cells[2][2],2);
});
test('повтор не создаёт дубль и не меняет статус/комментарий владельца; другое тело конфликтует',()=>{
  const h=harness(),key=h.add(1),p=proposal(h,key),sheet=h.sheets.get('Предложения забегов');h.post(p);
  sheet.getRange(2,11,1,2).setValues([['На проверке','Проверить дату']]);
  assert.equal(h.post(p).proposal.duplicate,true);assert.equal(sheet.getLastRow(),2);assert.equal(sheet.cells[1][10],'На проверке');
  assert.equal(h.post({...p,data:{...p.data,name:'Другое имя'}}).error,'request_conflict');
});
test('неизвестный, отключённый и перевыпущенный ключи не отправляют заявки',()=>{
  const h=harness(),key=h.add(1);h.post(proposal(h,key));
  assert.equal(h.post(proposal(h,'f'.repeat(64))).error,'invalid_key');
  h.sheets.get('Участники').getRange(2,4).setValue('нет');assert.equal(h.post(proposal(h,key)).error,'inactive');
  h.sheets.get('Участники').getRange(2,4).setValue('да');h.sheets.get('Участники').getRange(2,3).setValue('new-hash');
  assert.equal(h.post(proposal(h,key)).error,'invalid_key');assert.equal(h.sheets.get('Предложения забегов').getLastRow(),2);
});
test('лимит 10 в час долговечен; повторы бесплатны, другой участник независим',()=>{
  const h=harness(),key=h.add(1),other=h.add(2),p=proposal(h,key);h.post(p);
  for(let n=1;n<10;n++){h.cache.clear();assert.equal(h.post(proposal(h,key)).ok,true);}
  assert.equal(h.post(proposal(h,key)).error,'proposal_limit');assert.equal(h.post(p).proposal.duplicate,true);
  assert.equal(h.post(proposal(h,other)).ok,true);h.state.now+=3600000;assert.equal(h.post(proposal(h,key)).ok,true);
});
test('обязательные поля, границы, год, URL и тип проверяются сервером',()=>{
  const h=harness(),key=h.add(1);
  for(const bad of [{name:''},{place:''},{date:'май 2026'},{source:'javascript:alert(1)'},{source:'https://a b.ru'},
    {type:'Подмена'},{details:'a'.repeat(1201)},{name:12},{source:'https://a@b.ru'},{place:'bad\u0000'}])
    assert.equal(h.post(proposal(h,key,{data:{...data(),...bad}})).error,'invalid_proposal');
  const long=proposal(h,key,{data:{...data(),details:'"'.repeat(1200),name:'"'.repeat(150),place:'"'.repeat(200)}});
  assert.equal(h.post(long).ok,true);
});
test('внешние строки экранированы как текст; исходный ключ не хранится',()=>{
  const h=harness(),key=h.add(1,'=IMPORTXML(секрет)'),p=proposal(h,key,{data:{...data(),name:'=1+1',place:'+1',details:'@SUM(A1)'}});
  assert.equal(h.post(p).ok,true);const row=h.sheets.get('Предложения забегов').cells[1];
  for(const index of [3,4,5,6,7,8,9]) assert.equal(row[index].startsWith("'"),true);
  assert.equal(JSON.stringify([...h.sheets.values()].map(s=>s.cells)).includes(key),false);assert.equal(JSON.stringify(h.props).includes(key),false);assert.equal(h.state.logs.length,0);
});
test('подготовка повторяема и сохраняет заявки, статусы, старые листы и защиты',()=>{
  const h=harness(),key=h.add(1);h.post(proposal(h,key));const sheet=h.sheets.get('Предложения забегов');
  sheet.getRange(2,11).setValue('Добавлено');h.ctx.setupTeamProposals();h.ctx.setupTeamProposals();
  assert.equal(sheet.getLastRow(),2);assert.equal(sheet.cells[1][10],'Добавлено');assert.equal(sheet.protections.length,1);
  assert.equal(sheet.protections[0].open[0].col,11);assert.equal(sheet.protections[0].open[0].cols,2);
  assert.equal(h.read(key).ok,true);
});
test('сбой после сохранения строки и до ответа: повтор возвращает прежнюю заявку',()=>{
  const h=harness(),key=h.add(1),p=proposal(h,key);h.state.failFlush=()=>true;
  assert.equal(h.post(p).error,'storage_unavailable');assert.equal(h.post(p).proposal.duplicate,true);
  assert.equal(h.sheets.get('Предложения забегов').getLastRow(),2);
});
test('старый лимит тела отметок сохранён; отсутствующий лист заявок — понятная ошибка',()=>{
  const h=harness(),key=h.add(1);const body=JSON.stringify(h.make(key))+' '.repeat(4096);
  assert.equal(JSON.parse(h.ctx.doPost({postData:{contents:body}}).getContent()).error,'invalid_request');
  h.sheets.delete('Предложения забегов');assert.equal(h.post(proposal(h,key)).error,'proposals_not_configured');
});
function clientFixture() {
  const h=harness(),key=h.add(1),calls=[];let lost=false,resolve=null;
  const client=ctx.api.create({endpoint:'https://script.google.com/macros/s/test/exec',
    storage:{getItem(){return null;},setItem(){},removeItem(){}},location:{hash:'#key='+key,pathname:'/',search:''},history:{replaceState(){}},
    fetch:async(url,init)=>{calls.push(init);const reply=init.method==='GET'?h.read(new URL(url).searchParams.get('key')):h.post(JSON.parse(init.body));
      if(init.method==='POST'&&resolve)await resolve;if(init.method==='POST'&&lost)throw Error('lost');return {ok:true,json:async()=>reply};}});
  return {h,client,calls,set lost(v){lost=v;},set wait(v){resolve=v;}};
}
test('клиент: потеря ответа, повтор того же UUID, нет автоматической отправки и секретов в state',async()=>{
  const f=clientFixture();await f.client.refresh();f.lost=true;assert.equal(await f.client.submitProposal(data()),false);
  assert.equal(f.client.state().proposal.retryable,true);assert.equal(f.calls.length,2);
  const body=f.calls.at(-1).body;f.lost=false;assert.equal(await f.client.submitProposal(null,{retry:true}),true);
  assert.equal(f.calls.at(-1).body,body);assert.equal(f.h.sheets.get('Предложения забегов').getLastRow(),2);
  assert.equal(f.client.state().proposal.status,'success');assert.equal(JSON.stringify(f.client.state()).includes(JSON.parse(body).key),false);
});
test('клиент: двойной клик, уход из вкладки и выход не порождают дубль и запоздалый успех',async()=>{
  const f=clientFixture();await f.client.refresh();let done;f.wait=new Promise(r=>done=r);
  const pending=f.client.submitProposal(data());assert.equal(f.client.state().proposal.status,'saving');
  assert.equal(await f.client.submitProposal(data()),false);await f.client.refresh();assert.equal(f.calls.length,2);
  await f.client.logout();done();assert.equal(await pending,false);assert.equal(f.client.state().proposal.status,'idle');
});
test('клиент: повтор заявки во время чтения не оставляет страницу в вечной загрузке',async()=>{
  // GET отвечает поздно, POST уже завершён: его ответ не должен менять фазу снова.
  const before=ctx.api.create;
  let finishRead;const server=harness(),key=server.add(1);let delayed=false;
  const c=before({endpoint:'https://script.google.com/macros/s/test/exec',location:{hash:'#key='+key,pathname:'/',search:''},history:{replaceState(){}},
    storage:{getItem(){return null;},setItem(){},removeItem(){}},fetch:async(url,init)=>{
      if(init.method==='GET'&&delayed) await new Promise(r=>finishRead=r);
      const result=init.method==='GET'?server.read(key):server.post(JSON.parse(init.body));
      if(init.method==='POST'&&!delayed)throw Error('lost');return {ok:true,json:async()=>result};}});
  await c.refresh();await c.submitProposal(data());delayed=true;const read=c.refresh();
  assert.equal(c.state().phase,'loading');assert.equal(await c.submitProposal(null,{retry:true}),true);
  assert.equal(c.state().phase,'ready');finishRead();await read;assert.equal(c.state().phase,'ready');
});
