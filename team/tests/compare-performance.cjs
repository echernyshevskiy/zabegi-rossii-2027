// Сравнивает обращения к подставленным сервисам; не измеряет скорость Google.
const {execFileSync}=require('node:child_process');
const {harness}=require('./team-harness.cjs');
function run(webSource) {
 const h=harness({webSource}),key=h.add(1),other=h.add(2);
 h.sheets.get('Точки поддержки').getRange(2,1,1,7).setValues([[900001,'','место','время','вода','контакт','да']]);
 h.post(h.make(key));h.post(h.make(other));h.post(h.make(key,{kind:'купил',distanceId:11}));
 const result=[];
 function sample(name,fn){h.state.calls=[];const reply=fn();if(!reply.ok)throw Error(reply.error);
   const calls=h.state.calls,counts={};for(const c of calls)if(c.method==='getValues')counts[c.sheet]=(counts[c.sheet]||0)+1;
   result.push({name,reads:counts,readsTotal:calls.filter(c=>c.method==='getValues').length,
     rowLookups:calls.filter(c=>c.method==='getLastRow').length,properties:calls.filter(c=>c.method==='getProperty').length,
     propertyWrites:calls.filter(c=>c.method==='setProperty').length,flushes:calls.filter(c=>c.method==='flush').length});}
 h.cache.clear();sample('Вход без сводки в кэше',()=>h.read(key));sample('Повторный вход',()=>h.read(key));
 h.read();sample('Гость с кэшем',()=>h.read());
 const request=h.make(key,{kind:'купил',distanceId:12});sample('Новая покупка',()=>h.post(request));
 sample('Повтор покупки',()=>h.post(request));sample('Снятие покупки',()=>h.post(h.make(key,{kind:'купил',distanceId:12,state:'снять'})));
 return result;
}
const beforeRef=process.argv[2]||'ed274ed';
const beforeSource=execFileSync('git',['show',beforeRef+':team/apps_script/Web.gs'],{encoding:'utf8'});
console.log(JSON.stringify({beforeRef,before:run(beforeSource),after:run()},null,2));
