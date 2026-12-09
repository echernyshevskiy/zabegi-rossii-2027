const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {harness}=require('./team-harness.cjs');
function setup(){
  const h=harness();vm.runInContext(fs.readFileSync(path.join(__dirname,'../apps_script/ProposalBridge.gs'),'utf8'),h.ctx);
  let busy=false;h.ctx.LockService.getUserLock=()=>({tryLock(){if(busy)return false;busy=true;return true;},releaseLock(){busy=false;}});
  h.props.TEAM_GITHUB_REPO='owner/calendar';h.props.TEAM_GITHUB_TOKEN='test-secret-token';
  const issues=[];let lose=false,fail=false,http=null;
  h.state.fetch=(url,options)=>{
    assert.ok(url.startsWith('https://api.github.com/repos/owner/calendar'));
    if(fail)throw Error('token-in-error');
    if(http && (!http.method || options.method===http.method)) return {getResponseCode:()=>http.code,getContentText:()=>'{"message":"private-secret-do-not-log"}'};
    let result;
    if(url.endsWith('/owner/calendar'))result={full_name:'owner/calendar',has_issues:true};
    else if(options.method==='post'){
      const body=JSON.parse(options.payload),number=issues.length+1;
      result={...body,number,html_url:'https://github.com/owner/calendar/issues/'+number,user:{login:'owner'}};
      issues.push(result);if(lose){lose=false;throw Error('lost-response');}
    }else result=issues;
    return {getResponseCode:()=>200,getContentText:()=>JSON.stringify(result)};
  };
  const key=h.add(1,'PRIVATE NICK'),id=crypto.randomUUID();
  h.post({protocol:'team-marks-v1',action:'proposal',key,requestId:id,data:{name:'Rosa Run',place:'Эстосадок',date:'8–10 октября 2027',source:'https://rosarun.ru/',type:'Трейл',details:''}});
  return {h,issues,id,key,setLose(){lose=true;},setFail(v){fail=v;},setHTTP(code,method){http={code,method};}};
}
test('private participant data never enters issue; sync is idempotent',()=>{
  const {h,issues,key}=setup();h.ctx.syncTeamProposalIssues();h.ctx.syncTeamProposalIssues();
  assert.equal(issues.length,1);assert.ok(!issues[0].body.includes('PRIVATE NICK'));assert.ok(!issues[0].body.includes(key));
  assert.match(issues[0].body,/race-proposal:v1/);
  // Same UTF-8 JSON contract is independently checked by test_proposal_inbox.py.
  assert.match(issues[0].body,/9fa36dd86d02ffdc554ad3a5f2ee1a33f7bb83fd94ecb334b354272223ca2c08/);
  assert.equal(h.sheets.get('Предложения забегов').cells[1][10],'На проверке');
  assert.equal(h.sheets.get('GitHub заявок').cells[1][2],1);
});
test('lost POST response is recovered by scanning issues, no duplicate',()=>{
  const {h,issues,setLose}=setup();setLose();h.ctx.syncTeamProposalIssues();
  assert.equal(issues.length,1);assert.equal(h.sheets.get('Предложения забегов').cells[1][10],'Новое');
  h.ctx.syncTeamProposalIssues();assert.equal(issues.length,1);assert.equal(h.sheets.get('GitHub заявок').cells[1][2],1);
});
test('outage preserves proposal and hides raw error/token',()=>{
  const {h,setFail}=setup();setFail(true);h.ctx.syncTeamProposalIssues();
  const row=h.sheets.get('GitHub заявок').cells[1];assert.equal(row[4],'Нужен повтор');
  assert.ok(!JSON.stringify(row).includes('token'));assert.equal(h.sheets.get('Предложения забегов').cells[1][10],'Новое');
});
test('changed submitted proposal is not silently rewritten or duplicated',()=>{
  const {h,issues}=setup();h.ctx.syncTeamProposalIssues();h.sheets.get('Предложения забегов').cells[1][4]='Другой старт';
  h.ctx.syncTeamProposalIssues();assert.equal(issues.length,1);assert.equal(h.sheets.get('GitHub заявок').cells[1][4],'Нужен повтор');
});
test('terminal decisions are preserved and not exported',()=>{
  for(const status of ['Отклонено','Добавлено']){const {h,issues}=setup();h.sheets.get('Предложения забегов').cells[1][10]=status;
    h.ctx.syncTeamProposalIssues();assert.equal(issues.length,0);assert.equal(h.sheets.get('Предложения забегов').cells[1][10],status);}
});
test('setup keeps only one timer and disable preserves sheets',()=>{
  const {h}=setup();h.ctx.enableTeamProposalBridge();h.ctx.enableTeamProposalBridge();
  assert.equal(h.ctx.ScriptApp.getProjectTriggers().filter(t=>t.getHandlerFunction()==='syncTeamProposalIssues').length,1);
  h.ctx.disableTeamProposalBridge();assert.equal(h.ctx.ScriptApp.getProjectTriggers().length,0);
  assert.ok(h.sheets.has('Предложения забегов'));assert.ok(h.sheets.has('GitHub заявок'));
});
test('GitHub outage does not prevent participant submitting or reading marks',()=>{
  const {h,key,setFail}=setup();setFail(true);h.ctx.syncTeamProposalIssues();
  assert.equal(h.read(key).ok,true);assert.equal(h.post(h.make(key)).ok,true);
});
test('payload escapes code fence and comment terminator from participant text',()=>{
  const {h}=setup();h.sheets.get('Предложения забегов').cells[1][9]='```\n<!-- -->';
  const payload=h.ctx.teamProposalPayload_(h.sheets.get('Предложения забегов').cells[1]);
  assert.equal((payload.body.match(/```/g)||[]).length,2);
});
test('saved Issue survives a temporarily busy marks lock',()=>{
  const {h,issues}=setup();h.state.busy=true;h.ctx.syncTeamProposalIssues();
  assert.equal(issues.length,1);assert.equal(h.sheets.get('Предложения забегов').cells[1][10],'Новое');
  h.state.busy=false;h.ctx.syncTeamProposalIssues();assert.equal(issues.length,1);
  assert.equal(h.sheets.get('Предложения забегов').cells[1][10],'На проверке');
  assert.equal(h.sheets.get('GitHub заявок').cells[1][4],'В очереди GitHub');
});
test('HTTP failures expose the stage and status, never raw API response or credentials',()=>{
  for(const code of [401,403,404,422,429,500]){
    const {h,issues,setHTTP}=setup();setHTTP(code,'post');h.ctx.syncTeamProposalIssues();
    const message=h.sheets.get('GitHub заявок').cells[1][6];
    assert.match(message,/создание Issue/);assert.ok(message.includes('HTTP '+code));
    assert.ok(!message.includes('private-secret'));assert.ok(!message.includes('test-secret-token'));
    assert.ok(h.state.logs.some(v=>v.includes('HTTP '+code)));assert.equal(issues.length,0);
  }
});
test('read permission failures are distinguished from create permission failures',()=>{
  const {h,setHTTP}=setup();setHTTP(403,'get');h.ctx.syncTeamProposalIssues();
  assert.match(h.sheets.get('GitHub заявок').cells[1][6],/чтение Issues.*HTTP 403/);
});
test('diagnostic is read-only and explains that write permission has not been tested',()=>{
  const {h,issues}=setup();const result=h.ctx.diagnoseTeamProposalBridge();
  assert.equal(issues.length,0);assert.match(result,/Право создания не проверялось/);
  assert.ok(!h.state.fetches.some(v=>v.options.method==='post'));
});
test('invalid input identifies validation stage without leaking private cells',()=>{
  const {h,issues}=setup();h.sheets.get('Предложения забегов').cells[1][8]='неизвестный тип';
  h.ctx.syncTeamProposalIssues();assert.equal(issues.length,0);
  const message=h.sheets.get('GitHub заявок').cells[1][6];assert.match(message,/проверка полей заявки/);
  assert.ok(!message.includes('PRIVATE NICK'));
});
