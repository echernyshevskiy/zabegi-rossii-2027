const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const assert=require('node:assert/strict');
const {test}=require('node:test');
const source=fs.readFileSync(path.join(__dirname,'../../work/team_join_ui.js'),'utf8');
// Плашка «Создайте аккаунт» — только для того, кто ещё не вошёл; вошедшему по ссылке она не нужна.
function render(state) {
  const elements=new Map();
  const get=id=>{if(!elements.has(id))elements.set(id,{hidden:false,disabled:false,textContent:'',value:'',href:'',
    setAttribute(){},focus(){},scrollIntoView(){}});return elements.get(id);};
  const ctx=vm.createContext({get,teamConfig:{},teamReader:null});
  vm.runInContext(source,ctx);
  ctx.renderTeamJoinState(state);
  return get('team-join').hidden;
}
test('team join: the invitation is hidden once the person has signed in with a personal link',()=>{
  assert.equal(render({hasKey:true,join:{found:true,available:true}}),true);
  assert.equal(render({hasKey:false,join:{found:true,available:true}}),false);
  assert.equal(render({hasKey:false,join:{found:true,status:'success'}}),true);
  assert.equal(render({hasKey:false,join:{}}),true);
});
