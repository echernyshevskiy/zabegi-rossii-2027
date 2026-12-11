function renderProposalState(state) {
  if (!teamConfig) return;
  const form=get('proposal-form'),identity=String(state.memberId??'');
  if (form.dataset.member!==identity) {form.reset();form.dataset.member=identity;}
  const member=state.hasKey&&state.memberId!==null&&state.memberId!==undefined&&!state.awaiting;
  form.hidden=!member;get('proposal-access').hidden=member;
  const action=state.proposal||{status:'idle',message:'',retryable:false};
  get('proposal-fields').disabled=state.writing||action.retryable||state.phase!=='ready';
  get('proposal-submit').disabled=state.writing||state.phase!=='ready';
  get('proposal-submit').hidden=action.retryable;
  get('proposal-submit').textContent=action.status==='saving'?'Отправляется…':'Отправить заявку';
  get('proposal-retry').hidden=!action.retryable;
  get('proposal-retry').disabled=state.writing;
  get('proposal-status').textContent=action.message||(member&&state.phase!=='ready'?
    'Отправка временно недоступна. Восстановите соединение и нажмите «Повторить чтение» в шапке.':'');
}
if (teamConfig) {
  const form=get('proposal-form'),open=get('proposal-open'),panel=get('proposal-panel');
  open.onclick=()=>{
    const state=teamReadState;
    const member=state.hasKey&&state.memberId!==null&&state.memberId!==undefined&&!state.awaiting;
    if (!member&&panel.hidden) {get('proposal-access').querySelector('[data-contact-type]')?.click();return;}
    panel.hidden=!panel.hidden;open.setAttribute('aria-expanded',String(!panel.hidden));
    if (!panel.hidden) {get('proposal-title').focus({preventScroll:true});panel.scrollIntoView({block:'nearest'});}
  };
  get('proposal-close').onclick=()=>{panel.hidden=true;open.setAttribute('aria-expanded','false');open.focus({preventScroll:true});};
  form.onsubmit=async event=>{
    event.preventDefault();
    const data={};for (const name of ['name','place','date','source','type','details']) data[name]=get('proposal-'+name).value;
    if (await teamReader.submitProposal(data)) form.reset();
  };
  get('proposal-retry').onclick=async()=>{if (await teamReader.submitProposal(null,{retry:true})) form.reset();};
  renderProposalState(teamReadState);
}
