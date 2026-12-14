// Секреты выводятся только в явном окне личной ссылки; state и сообщения их не содержат.
let teamJoinedLinkShown=false;
const teamLinkHelp='Сохраните ссылку, чтобы войти с другого браузера или устройства. Не пересылайте её другим. Потеряли ссылку — напишите нам.';
const teamLinkFirstHelp='Готово! Скопируйте персональную ссылку и сохраните её: по ней можно войти с другого браузера или устройства. Не пересылайте её, иначе другой человек сможет зайти в ваш аккаунт. В этом браузере вы уже вошли, повторять вход не нужно.';
function showTeamPersonalLink({focus=true,first=false}={}) {
  const link=teamReader?.personalLink();
  if (!link) return;
  get('team-link-value').value=link;get('team-link-status').textContent='';
  get('team-link-help').textContent=first?teamLinkFirstHelp:teamLinkHelp;
  get('team-personal-link').hidden=false;
  get('team-my-link').setAttribute('aria-expanded','true');
  if (focus) {get('team-link-help').focus({preventScroll:true});get('team-personal-link').scrollIntoView({block:'nearest'});}
}
function hideTeamPersonalLink({focus=false}={}) {
  get('team-personal-link').hidden=true;get('team-link-value').value='';get('team-link-status').textContent='';
  get('team-my-link').setAttribute('aria-expanded','false');
  if (focus&&!get('team-my-link').hidden) get('team-my-link').focus({preventScroll:true});
}
function renderTeamJoinState(state) {
  const entry=state.join||{},form=get('team-join-form');
  // Вошедшему по персональной ссылке приглашение создать аккаунт не показываем.
  get('team-join').hidden=state.hasKey||!entry.found||entry.status==='success';
  form.hidden=state.hasKey||!entry.available;
  form.setAttribute('aria-busy',String(entry.status==='saving'));
  get('team-join-nick').disabled=entry.status==='saving';
  get('team-join-submit').disabled=entry.status==='saving'||state.hasKey;
  get('team-join-submit').textContent=entry.status==='saving'?'Создаём аккаунт…':'Создать аккаунт';
  get('team-join-status').textContent=entry.message||'';
  get('team-my-link').hidden=!state.hasKey;
  get('team-join-owner').hidden=entry.status!=='error'||!teamConfig.feedbackUrl;
  if (teamConfig.feedbackUrl) get('team-join-owner').href=teamConfig.feedbackUrl;
  if (!state.hasKey) {hideTeamPersonalLink();teamJoinedLinkShown=false;}
  if (state.hasKey&&entry.status==='success'&&!teamJoinedLinkShown) {teamJoinedLinkShown=true;showTeamPersonalLink({first:true});}

}
function applyPendingTeamMarks(marks) {
  for (const mark of marks) {
    const id=String(mark.raceId),record=savedRaces.get(id)||{want:false,bought:new Set(),previous:[]};
    if (mark.kind==='хочу') record.want=mark.state==='поставить';
    else if (mark.state==='поставить') record.bought.add('distance:'+mark.distanceId);
    else record.bought.delete('distance:'+mark.distanceId);
    if (record.want||record.bought.size) savedRaces.set(id,record);else savedRaces.delete(id);
  }
  return writeShortlist(savedRaces);
}
