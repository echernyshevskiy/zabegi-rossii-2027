const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const assert=require('node:assert/strict');
const {test}=require('node:test');
const {harness}=require('./team-harness.cjs');
const root=path.join(__dirname,'../..');
const context=vm.createContext({URL,AbortController,setTimeout,clearTimeout});
vm.runInContext(fs.readFileSync(path.join(root,'work/team_activity.js'),'utf8')+'\nglobalThis.api=TeamRead;',context);
const api=context.api;
const endpoint='https://script.google.com/macros/s/test/exec';
const key='a'.repeat(64);
const guest={protocol:'team-marks-v1',ok:true,races:{2:{want:{count:1},run:{count:1},distances:{1:{count:1}}}}};
const member={protocol:'team-marks-v1',ok:true,me:{id:1,nick:'А'},races:{2:{
  want:{count:1,members:[{id:2,nick:'Б'}]},run:{count:1,members:[{id:1,nick:'А'}]},
  distances:{1:{count:1,members:[{id:1,nick:'А'}]}}
}}};
const plain=value=>JSON.parse(JSON.stringify(value));
const response=value=>({ok:true,json:async()=>structuredClone(value)});
function fixture(options={}) {
  const values=new Map(Object.entries(options.initial||{})),calls=[],states=[],replaced=[];
  const location={pathname:'/calendar/',search:'?view=list',hash:options.hash||''};
  const storage={getItem:k=>values.get(k)||null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
  const history={state:{keep:1},replaceState(state,title,url){replaced.push({state,title,url});location.hash=url.includes('#')?'#'+url.split('#')[1]:'';}};
  const client=api.create({endpoint,...options,storage:options.storage||storage,location,history,onChange:s=>states.push(s),
    fetch:async(url,init)=>{calls.push({url,init});return options.fetch?options.fetch(url,init):response(options.private?member:guest);}});
  return {client,values,calls,states,replaced,location};
}
test('без endpoint нет запросов, чтения ключа или изменения ссылки',async()=>{
  const h=fixture({endpoint:null,hash:'#key='+key,storage:{getItem(){throw Error('must not touch');}}});
  await h.client.refresh(); assert.equal(h.calls.length,0);assert.equal(h.replaced.length,0);assert.equal(h.client.state().enabled,false);
});
test('личный ключ берётся из # и сразу удаляется, остальные якоря и query сохраняются',async()=>{
  for(const hash of ['#catalog&key='+key,'#key='+key+'&catalog','#catalog?key='+key]) {
    const h=fixture({hash,private:true});
    assert.equal(h.replaced[0].url,'/calendar/?view=list#catalog');
    assert.equal(h.values.get(api.keyName),key);assert.equal(h.client.state().intro,true);
    await h.client.refresh();
    assert.equal(new URL(h.calls[0].url).searchParams.get('key'),key);
    assert.equal(h.client.state().me.nick,'А');
  }
});
test('ключ идёт только в GET Apps Script; без cookie и автоматической браузерной копии ответа',async()=>{
  const h=fixture({hash:'#key='+key,private:true});await h.client.refresh();
  const call=h.calls[0];assert.equal(new URL(call.url).origin,'https://script.google.com');
  assert.deepEqual(plain({method:call.init.method,mode:call.init.mode,credentials:call.init.credentials,cache:call.init.cache}),
    {method:'GET',mode:'cors',credentials:'omit',cache:'no-store'});
  assert.equal(call.init.body,undefined);assert.equal(call.init.headers,undefined);
  assert.ok([...h.values.keys()].every(k=>[api.keyName,api.introName].includes(k)));
});
test('повторное открытие узнаёт ключ; пояснение скрывается только после Понятно',async()=>{
  const h=fixture({hash:'#key='+key,private:true});h.client.acknowledge();
  const next=fixture({initial:Object.fromEntries(h.values),private:true});assert.equal(next.client.state().intro,false);
  await next.client.refresh();assert.equal(next.client.state().me.id,1);
});
test('неверная личная ссылка очищает старую личность и никогда не отправляет неверный ключ',async()=>{
  const h=fixture({hash:'#catalog&key=wrong',initial:{[api.keyName]:key}});await h.client.refresh();
  assert.equal(h.values.has(api.keyName),false);assert.equal(h.client.state().hasKey,false);
  assert.equal(h.location.hash,'#catalog');assert.equal(new URL(h.calls[0].url).searchParams.has('key'),false);
});
test('два ключа во фрагменте не выбираются наугад',async()=>{
  const h=fixture({hash:'#key='+key+'&key='+'b'.repeat(64)});await h.client.refresh();
  assert.equal(h.client.state().hasKey,false);assert.equal(h.location.hash,'');
});
test('выход удаляет только ключ и пояснение, сохраняет избранное и сразу убирает ники',async()=>{
  const h=fixture({hash:'#key='+key,initial:{'russia-races-2027-shortlist-v5':'favorites'},
    fetch:(url)=>response(new URL(url).searchParams.has('key')?member:guest)});
  await h.client.refresh();const pending=h.client.logout();
  assert.equal(h.client.state().me,null);assert.equal(h.client.state().snapshot,null);
  await pending;assert.equal(h.client.state().me,null);
  assert.equal(h.values.get('russia-races-2027-shortlist-v5'),'favorites');assert.equal(h.values.has(api.keyName),false);
  assert.equal(JSON.stringify(h.client.state().snapshot).includes('nick'),false);
});
test('запоздалый личный ответ после выхода не возвращает ники',async()=>{
  let resolve;
  const h=fixture({hash:'#key='+key,fetch:url=>new URL(url).searchParams.has('key')?new Promise(r=>resolve=r):response(guest)});
  const first=h.client.refresh();await h.client.logout();resolve(response(member));await first;
  assert.equal(h.client.state().me,null);assert.equal(h.client.state().hasKey,false);
  assert.equal(JSON.stringify(h.client.state().snapshot).includes('nick'),false);
});
test('недействительный или отключённый ключ забывается, затем читаются гостевые количества',async()=>{
  for(const error of ['invalid_key','inactive']){
    const h=fixture({hash:'#key='+key,fetch:url=>response(new URL(url).searchParams.has('key')?{ok:false,error}:guest)});
    await h.client.refresh();assert.equal(h.calls.length,2);assert.equal(h.client.state().phase,'ready');
    assert.equal(h.client.state().hasKey,false);assert.equal(h.client.state().me,null);assert.ok(h.client.state().accessError);
  }
});
test('ошибка сети после успеха убирает старые ники, показывает недоступность и допускает ручное повторение',async()=>{
  let failed=false;
  const h=fixture({hash:'#key='+key,fetch:()=>{if(failed)throw Error('internal-server-secret');return response(member);}});
  await h.client.refresh();failed=true;await h.client.refresh();
  assert.equal(h.client.state().phase,'unavailable');assert.equal(h.client.state().snapshot,null);assert.equal(h.client.state().me,null);
  assert.equal(JSON.stringify(h.client.state()).includes('internal-server-secret'),false);
  failed=false;await h.client.refresh();assert.equal(h.client.state().phase,'ready');
});
test('одновременные обновления объединяются, фоновых запросов и POST нет',async()=>{
  let resolve;const h=fixture({fetch:()=>new Promise(r=>resolve=r)});
  const a=h.client.refresh(),b=h.client.refresh();assert.equal(h.calls.length,1);resolve(response(guest));await Promise.all([a,b]);
  assert.equal(h.calls.length,1);assert.ok(h.calls.every(c=>c.init.method==='GET'));
});
test('запрет браузерного хранилища не ломает вход в текущей вкладке',async()=>{
  const deny=()=>{throw Error('denied');};const h=fixture({hash:'#key='+key,private:true,storage:{getItem:deny,setItem:deny,removeItem:deny}});
  await h.client.refresh();assert.equal(h.client.state().me.id,1);assert.equal(h.client.state().persistent,false);
});
test('ошибочный JSON, HTML вместо JSON и неправильные количества не превращаются в ложный успех',async()=>{
  for(const fetch of [()=>({ok:true,json:async()=>{throw Error('html');}}),()=>({ok:false}),()=>response({...guest,races:{2:{want:{count:-1}}}})]){
    const h=fixture({fetch});await h.client.refresh();assert.equal(h.client.state().phase,'unavailable');
  }
});
test('гостевой ответ с никами отклоняется; частный ответ не допускает одного покупателя одновременно в Хотят',()=>{
  assert.throws(()=>api.normalize(member,false));
  const duplicate=structuredClone(member);duplicate.races[2].want.members=[{id:1,nick:'А'}];
  assert.throws(()=>api.normalize(duplicate,true));
  const clean=api.normalize(guest,false);assert.equal(JSON.stringify(clean).includes('nick'),false);
});
test('сервер этапа 1 совместим: гость видит числа, участник — ники и только одного покупателя',async()=>{
  const server=harness();const a=server.add(1,'Участник А'),b=server.add(2,'Участник Б');
  server.post(server.make(a));server.post(server.make(b));server.post(server.make(a,{kind:'купил',distanceId:11}));
  const request=url=>response(server.read(new URL(url).searchParams.get('key')));
  const guestClient=fixture({fetch:request});await guestClient.client.refresh();
  assert.equal(guestClient.client.state().snapshot.races[900001].want.count,1);
  const person=fixture({hash:'#key='+a,fetch:request});await person.client.refresh();
  assert.deepEqual(plain(person.client.state().snapshot.races[900001].want.members),[{id:2,nick:'Участник Б'}]);
  assert.deepEqual(plain(person.client.state().snapshot.races[900001].run.members),[{id:1,nick:'Участник А'}]);
});
test('тексты из хранилища выводятся как текстовые узлы, а не HTML',()=>{
  const source=fs.readFileSync(path.join(root,'work/team_ui.js'),'utf8').split('let teamReader=null;')[0];
  const make=(tag,attrs={},label='')=>({tag,attrs,children:label?[label]:[],append(...items){this.children.push(...items);},classList:{add(){}}});
  const ctx=vm.createContext({make,teamConfig:{endpoint},teamReadState:{me:{id:1}},document:{}});
  vm.runInContext(source,ctx);
  const name='<img src=x onerror=alert(1)>';
  const line=ctx.teamGroupLine('Хотят',{count:1,members:[{id:1,nick:name}]});
  assert.equal(line.children[1],': '+name);assert.equal('innerHTML' in line,false);
});
