const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const {harness}=require('./team-harness.cjs');
const root=path.join(__dirname,'../..');
const ctx=vm.createContext({URL,AbortController,setTimeout,clearTimeout,crypto});
for(const file of ['team_activity.js','team_transfer.js'])vm.runInContext(fs.readFileSync(path.join(root,'work',file),'utf8'),ctx);
const api=vm.runInContext('TeamRead',ctx),Transfer=vm.runInContext('TeamTransfer',ctx);
const plain=v=>JSON.parse(JSON.stringify(v)),tick=()=>new Promise(r=>setImmediate(r));
const mark={raceId:900001,kind:'хочу',distanceId:null,state:'поставить'};
function fixture(options={}){
 const h=options.server||harness();h.state.ui=true;h.ctx.createTeamInvitation();
 const invite=h.state.dialog.match(/#join=([a-f0-9]{64})/)[1],values=new Map(options.initial||[]),calls=[],states=[],replaced=[],local=[];
 const location={origin:'https://calendar.example',pathname:'/races/',search:'?view=list',hash:options.hash??'#catalog&join='+invite};
 const storage=options.storage||{getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
 let lose=false,hold=false;
 const client=api.create({endpoint:'https://script.google.com/macros/s/test/exec',...options,storage,location,
  history:{state:{},replaceState(s,t,url){replaced.push(url);location.hash=url.includes('#')?'#'+url.split('#')[1]:'';}},
  onChange:s=>states.push(s),onPendingMarks:marks=>{local.push(...marks);return options.localSuccess!==false;},
  fetch:async(url,init)=>{
   const body=init.method==='POST'?JSON.parse(init.body):null;
   const data=body?h.post(body):h.read(new URL(url).searchParams.get('key'));
   const packet={url,init,body,data};calls.push(packet);
   if(hold)await new Promise(resolve=>packet.release=resolve);
   if(lose)throw Error('private-network-detail');
   return {ok:true,json:async()=>data};
  }});
 return {h,client,invite,values,calls,states,replaced,location,local,set lose(v){lose=v;},set hold(v){hold=v;}};
}
test('приглашение сразу убирается из адреса, не сохраняется и не отправляется при гостевом чтении',async()=>{
 const f=fixture();assert.equal(f.location.hash,'#catalog');assert.equal(f.client.state().join.available,true);
 await f.client.refresh();assert.equal(f.calls.length,1);assert.equal(f.calls[0].init.method,'GET');
 for(const value of [JSON.stringify(f.states),JSON.stringify([...f.values]),f.calls[0].url])assert.ok(!value.includes(f.invite));
});
test('успешное вступление: ключ сохранён, доступ сразу, личная ссылка только отдельным действием',async()=>{
 const f=fixture();await f.client.refresh();assert.equal(await f.client.join('  @runner  '),true);
 const state=f.client.state(),key=f.values.get(api.keyName);
 assert.equal(state.me.nick,'@runner');assert.equal(state.awaiting,false);assert.equal(state.phase,'ready');assert.equal(state.join.status,'success');
 assert.equal(state.snapshot.writable,true);assert.equal(await f.client.write(mark),true);
 assert.equal(new URL(f.client.personalLink()).hash,'#key='+key);assert.equal(new URL(f.client.personalLink()).search,'');
 for(const secret of [key,f.invite])assert.ok(!JSON.stringify(f.states).includes(secret));
 assert.ok(!JSON.stringify([...f.values]).includes(f.invite));
 const body=f.calls.find(p=>p.body?.action==='join');assert.equal(body.url.includes(f.invite),false);
 assert.equal(body.init.headers['Content-Type'],'text/plain;charset=UTF-8');assert.equal(body.init.credentials,'omit');
 await f.client.logout();assert.equal(f.client.state().join.found,false);assert.equal(f.client.personalLink(),null);
});
test('повторное нажатие во время вступления не отправляет второй запрос',async()=>{
 const f=fixture();f.hold=true;const joined=f.client.join('@runner');await tick();
 assert.equal(f.client.state().writing,true);assert.equal(await f.client.join('@runner'),false);assert.equal(f.calls.length,1);
 f.hold=false;f.calls[0].release();await joined;assert.equal(f.h.sheets.get('Участники').getLastRow(),2);
});
test('занятый Ник ТГ не создаёт дубль и не предлагает выдачу чужого ключа',async()=>{
 const f=fixture();f.h.add(1,'@Runner');assert.equal(await f.client.join('@runner'),false);
 assert.match(f.client.state().join.message,/ник уже занят/);assert.equal(f.client.state().hasKey,false);assert.equal(f.client.personalLink(),null);
 assert.equal(f.h.sheets.get('Участники').getLastRow(),2);
});
test('при потере ответа нет автоповтора, сохранения неизвестного ключа или подсказки сменить ник',async()=>{
 const f=fixture();f.lose=true;assert.equal(await f.client.join('@runner'),false);assert.equal(f.calls.length,1);
 assert.equal(f.client.state().hasKey,false);assert.match(f.client.state().join.message,/не создавайте другой ник/);
 f.lose=false;assert.equal(await f.client.join('@runner'),false);assert.match(f.client.state().join.message,/ник уже занят/);
 assert.equal(f.h.sheets.get('Участники').getLastRow(),2);assert.ok(!JSON.stringify(f.states).includes('private-network-detail'));
});
test('отозванное приглашение, ловушка и оба лимита дают понятные сообщения',async()=>{
 for(const kind of ['closed','trap','hour','invitation']){
  const f=fixture();
  if(kind==='closed')f.h.ctx.closeTeamInvitation();
  if(kind==='hour')f.h.props.TEAM_JOIN_RATE=JSON.stringify({version:1,times:Array(30).fill(f.h.state.now)});
  if(kind==='invitation'){const ledger=JSON.parse(f.h.props.TEAM_JOIN_ADMISSIONS);ledger.count=30;f.h.props.TEAM_JOIN_ADMISSIONS=JSON.stringify(ledger);}
  assert.equal(await f.client.join('@runner',kind==='trap'?'bot':''),false);
  assert.equal(f.client.state().hasKey,false);assert.ok(f.client.state().join.message.length>20);
 }
});
test('уже вошедший не заменяет аккаунт открытием приглашения',async()=>{
 const h=harness(),key=h.add(1,'@old');const f=fixture({server:h,initial:[[api.keyName,key]]});
 await f.client.refresh();assert.equal(await f.client.join('@new'),false);
 assert.equal(f.client.state().me.nick,'@old');assert.equal(f.values.get(api.keyName),key);
 assert.equal(f.calls.filter(p=>p.body?.action==='join').length,0);
});
test('неверные и повторяющиеся фрагменты удаляются, но не разрешают вступление',()=>{
 for(const hash of ['#join=bad','#join=bad&join=bad','#join=%xx','#join='+'a'.repeat(64)+'&key='+'b'.repeat(64)]){
  const f=fixture({hash});assert.equal(f.location.hash,'');assert.equal(f.client.state().join.available,false);
  assert.equal(f.client.state().hasKey,false);
 }
});
test('без хранилища страница не читает секреты, не отправляет запросы и не меняет прежний режим',async()=>{
 const f=fixture({endpoint:null});await f.client.refresh();assert.equal(await f.client.join('@runner'),false);
 assert.equal(f.calls.length,0);assert.equal(f.client.state().enabled,false);assert.equal(f.replaced.length,0);
});
test('выход во время ответа вступления не позволяет позднему ответу войти за пользователя',async()=>{
 const f=fixture();f.hold=true;const joining=f.client.join('@runner');await tick();
 f.hold=false;await f.client.logout();f.calls[0].release();await joining;
 assert.equal(f.client.state().hasKey,false);assert.equal(f.client.personalLink(),null);
});
test('запрет localStorage не мешает текущему входу и получению ссылки, потеря хранения видна',async()=>{
 const deny=()=>{throw Error('storage');},f=fixture({storage:{getItem:deny,setItem:deny,removeItem:deny}});
 assert.equal(await f.client.join('@runner'),true);assert.equal(f.client.state().persistent,false);
 assert.ok(f.client.personalLink());await f.client.logout();assert.equal(f.client.personalLink(),null);
});
test('личная ссылка работает и для ключа, выданного владельцем вручную',async()=>{
 const h=harness(),key=h.add(1,'@old');const f=fixture({server:h,hash:'#key='+key});await f.client.refresh();
 const href=f.client.personalLink();assert.equal(new URL(href).origin,'https://calendar.example');
 assert.equal(new URL(href).hash,'#key='+key);
 const other=fixture({server:h,hash:new URL(href).hash});await other.client.refresh();assert.equal(other.client.state().me.nick,'@old');
 await f.client.logout();assert.equal(f.client.personalLink(),null);assert.equal(JSON.stringify(f.client.state()).includes('@old'),false);
});
test('ожидающий получает гостевые количества и себя, не отправляет отметки или заявки',async()=>{
 const f=fixture();f.h.props.TEAM_JOIN_APPROVAL='да';const old=f.h.add(1,'@private');f.h.post(f.h.make(old));
 assert.equal(await f.client.join('@pending'),true);const state=f.client.state();assert.equal(state.awaiting,true);
 assert.equal(state.snapshot.writable,false);assert.ok(!JSON.stringify(state).includes('@private'));
 const before=f.calls.length;assert.equal(await f.client.write(mark),false);assert.equal(await f.client.submitProposal({}),false);assert.equal(f.calls.length,before);
 const normalized=api.normalize(f.h.read(f.values.get(api.keyName)),true);assert.equal(normalized.me.status,'pending');
 normalized.races[900001].want.members=[{id:1,nick:'@private'}];
 assert.throws(()=>api.normalize({protocol:'team-marks-v1',ok:true,...normalized},true));
});
test('нажатие до подтверждения ожидающего переходит в локальное избранное, не в общую запись',async()=>{
 const h=harness(),key=h.add(1,'@pending','ожидает');const f=fixture({server:h,hash:'#key='+key});
 f.hold=true;const reading=f.client.refresh(),writing=f.client.write(mark);await tick();
 f.hold=false;f.calls[0].release();await reading;assert.equal(await writing,false);
 assert.deepEqual(plain(f.local),[mark]);assert.equal(f.calls.filter(p=>p.body).length,0);assert.equal(f.client.state().operations.length,0);
});
test('после одобрения перенос локального избранного только явной командой, локальная копия до успеха сохраняется',async()=>{
 const f=fixture();f.h.props.TEAM_JOIN_APPROVAL='да';await f.client.join('@pending');
 const id=f.client.state().memberId,records=new Map([['900001',{want:true,bought:new Set(),previous:[]}]]);
 f.h.state.selection=f.h.sheets.get('Участники').getRange(2,1);f.h.ctx.approveSelectedTeamParticipants();await f.client.refresh();
 assert.equal(f.client.state().awaiting,false);assert.equal(f.h.read(f.values.get(api.keyName)).own.length,0);
 const transfer=Transfer.create({storage:{getItem:()=>null,setItem(){}},memberId:id,records,races:[{id:900001,detail:{slots:[]}}],client:f.client});
 assert.equal(records.size,1);await transfer.run();assert.equal(records.size,0);assert.equal(f.h.read(f.values.get(api.keyName)).own.length,1);
});
test('ожидание сохраняет локальный режим при сетевой ошибке, отключённый ключ отзывается',async()=>{
 const f=fixture();f.h.props.TEAM_JOIN_APPROVAL='да';await f.client.join('@pending');f.lose=true;await f.client.refresh();
 assert.equal(f.client.state().awaiting,true);assert.equal(await f.client.write(mark),false);
 f.lose=false;f.h.sheets.get('Участники').getRange(2,4).setValue('нет');f.h.ctx.teamInvalidate_();await f.client.refresh();
 assert.equal(f.client.state().hasKey,false);assert.equal(f.client.state().awaiting,false);assert.equal(f.client.personalLink(),null);
});
test('форма явно просит Ник ТГ, ловушка исключена из клавиатуры и доступного дерева',()=>{
 const html=fs.readFileSync(path.join(root,'work/team_join_form.html'),'utf8');
 assert.match(html,/<label for="team-join-nick">Ник в Telegram<\/label>/);assert.match(html,/ваш ник в Telegram/);
 assert.match(html,/<div hidden inert aria-hidden="true">/);assert.match(html,/id="team-join-website"[^>]*tabindex="-1"[^>]*autocomplete="off"/);
 assert.ok(!html.includes('innerHTML'));assert.match(html,/readonly autocomplete="off"/);
});
test('неправильный Ник ТГ отклоняется до запроса, формулы и управляющие символы не проходят',async()=>{
 const f=fixture();for(const nick of ['', ' ', 'a'.repeat(41), '=1+1', '@runner\n', "'runner"]){
  assert.equal(await f.client.join(nick),false);assert.match(f.client.state().join.message,/ник в Telegram/);
 }
 assert.equal(f.calls.length,0);
});
test('не удалось сохранить ранние локальные отметки ожидающего — видимое предупреждение',async()=>{
 const h=harness(),key=h.add(1,'@pending','ожидает'),f=fixture({server:h,hash:'#key='+key,localSuccess:false});
 f.hold=true;const reading=f.client.refresh(),writing=f.client.write(mark);await tick();
 f.hold=false;f.calls[0].release();await reading;await writing;
 assert.match(f.client.state().accessError,/только в этой вкладке/);assert.deepEqual(plain(f.local),[mark]);
});
test('неизвестный статус и собственные общие отметки ожидающего не признаются корректным ответом',()=>{
 const base={protocol:'team-marks-v1',ok:true,races:{},supportPoints:[],me:{id:1,nick:'@runner'},own:[]};
 assert.throws(()=>api.normalize({...base,me:{...base.me,status:'disabled'}},true));
 assert.throws(()=>api.normalize({...base,me:{...base.me,status:'pending'},own:[{raceId:900001,kind:'хочу',distanceId:null}]},true));
});
test('после вступления новый участник сохраняет отметку в fast с текущим протоколом временных запросов',async()=>{
 const h=harness();h.ctx.enableTeamFastStore();
 const f=fixture({server:h,now:()=>h.state.now});assert.equal(await f.client.join('@fast'),true);
 assert.equal(await f.client.write(mark),true);assert.equal(f.client.state().own.length,1);
 const request=f.calls.find(call=>call.body?.kind==='хочу').body;
 assert.equal(request.requestId[14],'7');
 assert.equal(h.read(f.values.get(api.keyName)).own.length,1);
});
