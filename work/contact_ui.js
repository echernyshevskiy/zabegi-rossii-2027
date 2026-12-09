if(teamConfig) {
  const form=get('contact-form'),panel=get('contact-panel'),open=get('contact-open'),send=get('contact-send'),retry=get('contact-retry');
  let contactStorage=null;try{contactStorage=window.localStorage;}catch(_){}
  const client=GuestContact.create({endpoint:teamConfig.endpoint,storage:contactStorage,onChange:state=>{
    get('contact-fields').disabled=state.status==='saving'||state.retryable;
    send.disabled=state.status==='saving';send.hidden=state.retryable;
    retry.hidden=!state.retryable;retry.disabled=state.status==='saving';
    send.textContent=state.status==='saving'?'Отправляется…':'Отправить обращение';
    get('contact-status').textContent=state.message;
    form.setAttribute('aria-busy',String(state.status==='saving'));
    if(state.status==='success')form.reset();
  }});
  function showContact(type) {
    panel.hidden=false;open.setAttribute('aria-expanded','true');
    if(type&&!client.state().retryable&&client.state().status!=='saving')get('contact-type').value=type;
    get('contact-title').focus({preventScroll:true});panel.scrollIntoView({block:'start',behavior:'auto'});
  }
  open.onclick=()=>showContact();
  for(const button of document.querySelectorAll('[data-contact-type]'))button.onclick=()=>showContact(button.dataset.contactType);
  get('contact-close').onclick=()=>{panel.hidden=true;open.setAttribute('aria-expanded','false');open.focus({preventScroll:true});};
  form.onsubmit=async event=>{event.preventDefault();await client.send({type:get('contact-type').value,message:get('contact-message').value,
    source:get('contact-source').value,contact:get('contact-reply').value,website:get('contact-website').value});};
  retry.onclick=()=>client.send(null,{retry:true});
}
