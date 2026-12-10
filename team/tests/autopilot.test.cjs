const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../../work/planning.js'),'utf8');
const script=name=>source.match(new RegExp('function '+name+'\\([^]*?(?=\\nfunction |$)'))[0];
test('explicit cancellation closes registration and disables reminders even if an old state was open',()=>{
  const ctx=vm.createContext({registrationNow:new Date('2026-12-10T12:00:00Z')});
  vm.runInContext(script('registrationPresentation'),ctx);
  const view=ctx.registrationPresentation({detail:{state:'open',cancelled:true,regUrl:'https://example.org'}});
  assert.equal(view.state,'closed');assert.equal(view.label,'Старт отменён');assert.equal(view.reminderDate,'');assert.equal(view.check,null);
});
