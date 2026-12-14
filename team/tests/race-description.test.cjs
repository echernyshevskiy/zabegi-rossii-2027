const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../work/planning.js'),'utf8');
function script(name) {return source.match(new RegExp('function '+name+'\\([^]*?(?=\\n(?:\\/\\/[^\\n]*\\n)*function |$)'))[0];}
const ctx=vm.createContext({});
vm.runInContext(source.match(/const uncertainText=[^\n]*/)[0]+"\n"+['confidentText','repeatsPlace','logistics','noteParagraphs','raceDescription','aboutParagraphs'].map(script).join('\n'),ctx);

test('описание заменяет примечание, сведения о трассе остаются',()=>{
  const race={note:'Бег по льду. Фестиваль три дня.',place:'Старая Ангасолка'};
  const info={description:'Зимний забег по льду. Фестиваль длится три дня.',terrain:'Лёд и снег.'};
  assert.equal(ctx.raceDescription(info),'Зимний забег по льду. Фестиваль длится три дня.');
  assert.deepEqual([...ctx.aboutParagraphs(race,info)],['Лёд и снег.']);
});

test('без описания показывается примечание, как раньше',()=>{
  const race={note:'Бег по льду. Фестиваль три дня.',place:''};
  assert.equal(ctx.raceDescription({}),'');
  assert.deepEqual([...ctx.aboutParagraphs(race,{terrain:'Лёд.'})],['Бег по льду.','Фестиваль три дня.','Лёд.']);
});
