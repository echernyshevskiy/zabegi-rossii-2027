const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../../work/report.template.html'),'utf8');
const script=html.slice(html.indexOf('const aboutLink='),html.indexOf('const topObserver='));
function setup(hash='') {
  const calls=[];let click;
  const location={hash};
  const context={location,history:{pushState:(_state,_title,url)=>{calls.push(['history',url]);location.hash=url;}},
    document:{querySelector:()=>({addEventListener:(_name,handler)=>{click=handler;}})},
    get:id=>({focus:options=>calls.push(['focus',id,options]),scrollIntoView:options=>calls.push(['scroll',id,options])})};
  vm.runInNewContext(script,context);
  return {calls,click:(extra={})=>click({button:0,preventDefault:()=>calls.push(['preventDefault']),...extra})};
}
test('About jumps to footer immediately and moves keyboard focus',()=>{
  const {calls,click}=setup();click();
  assert.deepEqual(JSON.parse(JSON.stringify(calls)),[
    ['preventDefault'],['history','#about'],['focus','about-title',{preventScroll:true}],['scroll','about',{block:'start',behavior:'instant'}]
  ]);
});
test('Repeated About activation still scrolls without adding a duplicate history entry',()=>{
  const {calls,click}=setup('#about');click();click();
  assert.equal(calls.filter(c=>c[0]==='scroll').length,2);
  assert.equal(calls.filter(c=>c[0]==='history').length,0);
});
test('Modified clicks retain native link behavior',()=>{
  for(const extra of [{ctrlKey:true},{metaKey:true},{shiftKey:true},{altKey:true},{button:1}]){
    const {calls,click}=setup();click(extra);assert.deepEqual(calls,[]);
  }
});
