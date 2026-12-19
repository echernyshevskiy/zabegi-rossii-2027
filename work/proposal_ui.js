const proposalMonths=['январь','февраль','март','апрель','май','июнь','июль','август','сентябрь','октябрь','ноябрь','декабрь'];
const proposalMonthsOf=['января','февраля','марта','апреля','мая','июня','июля','августа','сентября','октября','ноября','декабря'];
// Дату пишут как удобно: «15.05.2027», «15.5.27», «15/05», «2027-05-15», «05.2027», «15 мая», «май».
// В заявку уходит одна запись — «15 мая 2027» или «май 2027»: её понимают таблица, очередь заявок и сборщик.
// Свободный текст с годом 2027 («конец мая 2027», «15–16 мая 2027») остаётся как есть.
function proposalDate(input) {
  const text=input.replace(/[\s\u00a0]+/g,' ').trim(),low=text.toLocaleLowerCase('ru').replace(/ (?:г\.?|года?)$/,'');
  if (!text) return {value:'',error:'Укажите дату или месяц.'};
  const wrongYear={value:'',error:'Календарь — на 2027 год: укажите дату в 2027 году.'};
  const wrongDate={value:'',error:'Такой даты нет. Например: 15.05.2027 или 05.2027.'};
  const answer=(day,month,year='2027')=>{
    if (!['27','2027'].includes(year)) return wrongYear;
    const m=Number(month),d=day===null?1:Number(day);
    if (m<1||m>12||d<1||d>new Date(Date.UTC(2027,m,0)).getUTCDate()) return wrongDate;
    return {value:(day===null?proposalMonths[m-1]:d+' '+proposalMonthsOf[m-1])+' 2027',error:''};
  };
  let found=low.match(/^(\d{4})[.\/-](\d{1,2})(?:[.\/-](\d{1,2}))?$/);
  if (found) return answer(found[3]??null,found[2],found[1]);
  found=low.match(/^(\d{1,2}) ?[.\/-] ?(\d{1,2}) ?[.\/-] ?(\d{4}|\d{2})\.?$/);
  if (found) return answer(found[1],found[2],found[3]);
  found=low.match(/^(\d{1,2}) ?[.\/-] ?(\d{4})$/);
  if (found) return answer(null,found[1],found[2]);
  found=low.match(/^(\d{1,2})[.\/](\d{1,2})\.?$/);
  // «05.27» — месяц и год, «15.05» — день и месяц.
  if (found) return found[2]==='27'?answer(null,found[1],'27'):answer(found[1],found[2]);
  found=low.match(/^(?:(\d{1,2}) )?([а-яё]+)(?: (\d{4}|\d{2}))?$/);
  if (found) {
    const month=[proposalMonths,proposalMonthsOf].map(list=>list.indexOf(found[2])).find(index=>index>=0);
    if (month!==undefined) return answer(found[1]??null,month+1,found[3]);
  }
  if (text.includes('2027')) return {value:text,error:''};
  if (/(?:^|\D)20\d\d(?!\d)/.test(text)) return wrongYear;
  return {value:'',error:'Не получилось понять дату. Например: 15.05.2027, 05.2027 или 15 мая.'};
}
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
  // Под полем видно, как дата прочитана; ошибка называет причину, а не просто не пускает дальше.
  const date=get('proposal-date'),hint=get('proposal-date-hint'),example=hint.textContent;
  const checkDate=()=>{
    const {value,error}=proposalDate(date.value);
    date.setCustomValidity(date.value.trim()?error:'');
    const read=Boolean(value)&&value!==date.value.trim();
    hint.textContent=read?'Дата: '+value:example;hint.classList.toggle('is-read',read);
  };
  date.oninput=checkDate;
  form.onreset=()=>{date.setCustomValidity('');hint.textContent=example;hint.classList.remove('is-read');};
  form.onsubmit=async event=>{
    event.preventDefault();checkDate();
    if (!form.reportValidity()) return;
    const data={};for (const name of ['name','place','date','source','type','details']) data[name]=get('proposal-'+name).value;
    data.date=proposalDate(data.date).value||data.date;
    if (await teamReader.submitProposal(data)) form.reset();
  };
  get('proposal-retry').onclick=async()=>{if (await teamReader.submitProposal(null,{retry:true})) form.reset();};
  renderProposalState(teamReadState);
}
