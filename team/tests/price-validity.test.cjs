const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../work/planning.js'),'utf8');
function script(name) {return source.match(new RegExp('function '+name+'\\([^]*?(?=\\nfunction |$)'))[0];}
function context(now) {
  const make=(tag,attrs={},text='')=>({tag,attrs:{...attrs},children:[text],
    append(...items){this.children.push(...items);},setAttribute(key,value){this.attrs[key]=value;}});
  const ctx=vm.createContext({registrationNow:new Date(now),nf:new Intl.NumberFormat('ru-RU'),
    make,dateLabel:date=>date,link:(url,text)=>make('a',{href:url},text)});
  vm.runInContext(['showPrice','priceValidity','priceElement'].map(script).join('\n'),ctx);
  return ctx;
}
function text(node) {return typeof node==='string'?node:(node.children||[]).map(text).join(' ');}

test('цена действует включительно до конца указанного московского дня',()=>{
  const ctx=context('2027-01-31T20:59:59Z');
  const price={price:4700,priceUntil:'2027-01-31'};
  assert.equal(ctx.priceValidity(price).expired,false);
  assert.equal(ctx.priceValidity(price,new Date('2027-01-31T21:00:00Z')).expired,true);
  assert.equal(ctx.priceValidity({price:4700}).expired,false);
  assert.equal(ctx.priceValidity({priceUntil:'2027-01-31'}).expired,false);
  assert.equal(ctx.priceValidity({price:0,priceUntil:'2026-12-06'}).expired,true);
});

test('показывается только текущая цена; после срока — предупреждение, срок и ссылки не выводятся',()=>{
  const ctx=context('2027-02-01T08:00:00Z');
  const component=ctx.priceElement({price:4700,priceUntil:'2027-01-31',priceSource:'https://example.org/prices'});
  assert.match(text(component),/4\s*700 ₽/);
  assert.match(text(component),/Цена могла измениться, проверьте у организатора/);
  assert.doesNotMatch(text(component),/включительно/);
  // В карточке остаётся только ссылка на сайт забега в названии.
  assert.equal(component.children.some(n=>n?.tag==='a'),false);
  const current=context('2027-01-31T08:00:00Z').priceElement({price:4700,priceUntil:'2027-01-31'});
  assert.doesNotMatch(text(current),/Цена могла измениться|включительно/);
});

test('открытая страница обновляет предупреждение в полночь без изменения регистрации',()=>{
  const ctx=context('2027-01-31T20:59:59Z');
  const NativeDate=Date;
  ctx.Date=class extends NativeDate {constructor(...args){super(...(args.length?args:['2027-01-31T21:00:00Z']));}};
  ctx.races=[{detail:{slots:[{price:4700,priceUntil:'2027-01-31'}]}}];
  ctx.publishedRaces=ctx.catalogRaces=ctx.races;ctx.raceIsPast=()=>false;
  ctx.raceOptions=r=>r.detail.slots;
  ctx.registrationPresentation=()=>({state:'open',label:'Регистрация открыта'});
  let refresh=0;
  ctx.refresh=()=>refresh++;
  vm.runInContext(script('updateRegistrationClock'),ctx);
  ctx.updateRegistrationClock();
  assert.equal(refresh,1);
  ctx.updateRegistrationClock();
  assert.equal(refresh,1);
});
