const GuestContact=(()=>{
  const protocol='team-marks-v1',storageKey='calendar-contact-client-v1';
  function create(options) {
    const fetcher=options.fetch||globalThis.fetch,uuid=()=>globalThis.crypto.randomUUID();
    let clientId=uuid(),pending=null,busy=false;
    try {const saved=options.storage?.getItem(storageKey);if(/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(saved||''))clientId=saved;else options.storage?.setItem(storageKey,clientId);} catch(_) {}
    let state={status:'idle',message:'',retryable:false,requestId:null};
    const emit=patch=>{state={...state,...patch};options.onChange?.({...state});};
    async function request(url,init) {
      const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),options.timeout||25000);
      try {const response=await fetcher(url,{...init,signal:controller.signal,credentials:'omit',cache:'no-store',referrerPolicy:'no-referrer'});
        if(!response.ok)throw Error('network');const reply=await response.json();
        if(reply?.protocol!==protocol||typeof reply.ok!=='boolean')throw Error('protocol');return reply;
      } finally {clearTimeout(timer);}
    }
    function valid(data) {
      return data && ['Ошибка в календаре','Предложить забег','Идея улучшения','Другое'].includes(data.type) &&
        typeof data.message==='string' && data.message.trim() && data.message.length<=2000 &&
        typeof data.source==='string' && data.source.length<=1000 &&
        (!data.source || (/^https?:\/\/[^\s/?#@<>]+(?:[/?#][^\s<>]*)?$/.test(data.source) && !/[?#&]key=/i.test(data.source))) &&
        typeof data.contact==='string' && data.contact.length<=200 && !data.website;
    }
    async function send(data,{retry=false}={}) {
      if(busy)return false;
      if(retry&&!pending)return false;
      if(!retry&&pending)return false;
      if(!retry&&!valid(data)){emit({status:'error',message:'Проверьте текст и ссылку обращения. Личную ссылку участника не прикладывайте.',retryable:false});return false;}
      busy=true;emit({status:'saving',message:retry?'Проверяем повторную отправку…':'Отправляем обращение…',retryable:false});
      let posting=false;
      try {
        if(!retry) {
          const url=new URL(options.endpoint);url.searchParams.set('action','contact');url.searchParams.set('clientId',clientId);
          const result=await request(url.href,{method:'GET'}),t=result.contactTicket;
          if(!result.ok){emit({status:'error',message:result.message||'Форма пока недоступна. Попробуйте позже.',retryable:false});return false;}
          if(!t||t.clientId!==clientId||!Number.isSafeInteger(t.issuedAt)||!/^[a-f0-9]{64}$/.test(t.proof||''))throw Error('ticket');
          pending={protocol,action:'contact',requestId:uuid(),clientId,issuedAt:t.issuedAt,proof:t.proof,
            data:Object.fromEntries(['type','message','source','contact','website'].map(k=>[k,String(data[k]||'').trim()]))};
        }
        posting=true;
        const result=await request(options.endpoint,{method:'POST',headers:{'Content-Type':'text/plain;charset=UTF-8'},body:JSON.stringify(pending)});
        if(result.ok&&result.contact?.requestId===pending.requestId&&typeof result.contact.duplicate==='boolean') {
          const id=pending.requestId;pending=null;
          emit({status:'success',message:'Обращение получено. Номер: '+id+'.',requestId:id,retryable:false});return true;
        }
        if(result.ok)throw Error('receipt');
        if(['invalid_contact','invalid_request','contact_expired','contact_limit'].includes(result.error)) {
          pending=null;emit({status:'error',message:result.message||'Проверьте поля и попробуйте ещё раз.',retryable:false});return false;
        }
        emit({status:'error',message:'Не удалось подтвердить отправку. Нажмите «Повторить отправку»: новое обращение не создастся.',retryable:true});return false;
      } catch(error) {
        const retryable=posting&&!!pending;
        emit({status:'error',message:retryable?'Ответ не получен. Нажмите «Повторить отправку», сохранив страницу открытой.':
          ['ticket','protocol'].includes(error.message)?'Форма пока недоступна. Попробуйте позже или напишите владельцу.':
          'Не удалось открыть отправку. Проверьте соединение и попробуйте ещё раз.',retryable});return false;
      } finally {busy=false;}
    }
    return {send,state:()=>({...state})};
  }
  return {create};
})();
