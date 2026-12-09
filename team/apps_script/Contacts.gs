// Обращения без ключа участника. Только закрытая таблица; передача в GitHub — вручную владельцем.
function teamContactData_(data) {
  const fields={type:40,message:2000,source:1000,contact:200,website:100};
  if (!data || Array.isArray(data) || typeof data!=='object' || Object.keys(data).some(k=>!Object.prototype.hasOwnProperty.call(fields,k))) TeamCore.fail('invalid_contact');
  const clean={};
  for (const [key,max] of Object.entries(fields)) {
    if (data[key]!==undefined && typeof data[key]!=='string') TeamCore.fail('invalid_contact');
    clean[key]=(data[key]||'').trim();
    if (clean[key].length>max || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(clean[key])) TeamCore.fail('invalid_contact');
  }
  if (!['Ошибка в календаре','Предложить забег','Идея улучшения','Другое'].includes(clean.type) || !clean.message || clean.website ||
      (clean.source && (!/^https?:\/\/[^\s/?#@<>]+(?:[/?#][^\s<>]*)?$/.test(clean.source) || /[?#&]key=/i.test(clean.source)))) TeamCore.fail('invalid_contact');
  return clean;
}
function teamContactSeal_(clientId,issuedAt,config) {
  return teamHash_('calendar-contact-v1:'+clientId+':'+issuedAt,config.salt);
}
function teamContactTicket_(params) {
  if (Object.keys(params).some(k=>!['action','clientId'].includes(k)) ||
      typeof params.clientId!=='string' || !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(params.clientId)) TeamCore.fail('invalid_request');
  const config=teamConfig_();
  if (teamProps_().getProperty('TEAM_CONTACT_ENABLED')!=='да') TeamCore.fail('contacts_not_configured');
  const issuedAt=Date.now();
  return {protocol:TeamCore.protocol,ok:true,contactTicket:{clientId:params.clientId,issuedAt,
    proof:teamContactSeal_(params.clientId,issuedAt,config)}};
}
function teamSubmitContact_(value) {
  const keys=['protocol','action','requestId','clientId','issuedAt','proof','data'];
  const uuid=s=>typeof s==='string' && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(s);
  if (!value || Object.keys(value).some(k=>!keys.includes(k)) || value.protocol!==TeamCore.protocol || value.action!=='contact' ||
      !uuid(value.requestId) || !uuid(value.clientId) || !Number.isSafeInteger(value.issuedAt) ||
      typeof value.proof!=='string' || !/^[a-f0-9]{64}$/.test(value.proof)) TeamCore.fail('invalid_request');
  const data=teamContactData_(value.data);
  return teamLocked_(()=>{
    const config=teamConfig_(),now=Date.now();
    if (value.proof!==teamContactSeal_(value.clientId,value.issuedAt,config)) TeamCore.fail('invalid_request');
    const book=teamBook_(config),sheet=book.getSheetByName(TEAM_SHEETS.contacts[0]);
    if (!sheet) TeamCore.fail('contacts_not_configured');
    const rows=teamRows_(book,'contacts'),sender=teamHash_(value.clientId,config.salt+':contact-client');
    const fingerprint=teamHash_(JSON.stringify(data),config.salt+':contact-data');
    const previous=rows.find(r=>r[0]===value.requestId);
    if (previous) {
      if (previous[10]!==sender || previous[9]!==fingerprint) TeamCore.fail('request_conflict');
      return {protocol:TeamCore.protocol,ok:true,contact:{requestId:value.requestId,duplicate:true}};
    }
    if (teamProps_().getProperty('TEAM_CONTACT_ENABLED')!=='да') TeamCore.fail('contacts_not_configured');
    if (value.issuedAt>now+30000 || now-value.issuedAt>1800000) TeamCore.fail('contact_expired');
    const recent=rows.filter(r=>{const age=now-new Date(r[1]).getTime();return age>=0 && age<3600000;});
    if (recent.length>=30 || recent.filter(r=>r[10]===sender).length>=3) TeamCore.fail('contact_limit');
    const literal=text=>"'"+text,row=sheet.getLastRow()+1;
    teamEnsureRows_(sheet,row);
    sheet.getRange(row,1,1,11).setValues([[value.requestId,new Date(now),literal(data.type),literal(data.message),
      literal(data.source),literal(data.contact),'Новое','','',fingerprint,sender]]);
    SpreadsheetApp.flush();
    return {protocol:TeamCore.protocol,ok:true,contact:{requestId:value.requestId,duplicate:false}};
  });
}
function setupTeamContacts() {
  return teamLocked_(()=>{
    const config=teamConfig_(),book=SpreadsheetApp.getActiveSpreadsheet();
    if (!book || book.getId()!==config.bookId) throw Error('Откройте рабочую таблицу календаря.');
    const [name,headers]=TEAM_SHEETS.contacts,sheet=book.getSheetByName(name)||book.insertSheet(name);
    if (!sheet.getLastRow()) sheet.getRange(1,1,1,headers.length).setValues([headers]);
    else if (JSON.stringify(sheet.getRange(1,1,1,headers.length).getValues()[0])!==JSON.stringify(headers)) throw Error('Проверьте заголовки листа «Обращения гостей». Данные сохранены.');
    const count=sheet.getMaxRows()-1,description='Забеги: обращения — служебные поля';
    const protection=sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET).find(p=>p.getDescription()===description)||sheet.protect().setDescription(description);
    protection.setWarningOnly(true);protection.setUnprotectedRanges([sheet.getRange(2,3,count,6)]);
    sheet.setFrozenRows(1);sheet.getRange(1,1,1,headers.length).setFontWeight('bold');
    sheet.getRange(2,2,count,1).setNumberFormat('dd.mm.yyyy hh:mm:ss');
    sheet.getRange(2,7,count,1).setDataValidation(SpreadsheetApp.newDataValidation().requireValueInList(
      ['Новое','На проверке','К передаче','Передано','Закрыто'],true).setAllowInvalid(false).build());
    SpreadsheetApp.flush();teamProps_().setProperty('TEAM_CONTACT_ENABLED','да');
    return 'Форма обращений включена. Обновите существующее развёртывание Apps Script.';
  });
}
function disableTeamContacts() {
  teamProps_().setProperty('TEAM_CONTACT_ENABLED','нет');
  return 'Новые обращения отключены. Полученные обращения сохранены.';
}
function teamContactPublic_(row) {
  const text=v=>String(v??'').replace(/^'/,'').trim();
  const data=teamContactData_({type:text(row[2]),message:text(row[3]),source:text(row[4])});
  const id=text(row[0]);
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(id)) throw Error('Некорректный номер обращения');
  const publicData={type:data.type,message:data.message,source:data.source};
  const digest=teamHash_(JSON.stringify(publicData),'calendar-contact-public-v1');
  const marker='<!-- calendar-contact:v1 '+id+' '+digest+' -->';
  return {id,marker,title:'[Обращение] '+data.type,body:marker+'\n\nПроверено владельцем для передачи в публичную очередь. Сведения гостя требуют проверки.\n\n```json\n'+
    JSON.stringify(publicData,null,2).replace(/`/g,'\\u0060').replace(/</g,'\\u003c')+'\n```\n'};
}
function forwardSelectedTeamContacts() {
  if (typeof teamProposalBridgeConfig_!=='function') throw Error('Добавьте ProposalBridge.gs по инструкции очереди.');
  return teamLocked_(()=>{
    // Выделение принадлежит открытой таблице пользователя, а не экземпляру openById.
    const book=SpreadsheetApp.getActiveSpreadsheet();
    if (!book || book.getId()!==teamConfig_().bookId) throw Error('Откройте рабочую таблицу календаря и запустите передачу из её меню «Забеги».');
    const range=book.getActiveRange();
    if (!range) throw Error('На листе «Обращения гостей» нажмите любую ячейку нужного обращения, затем выберите передачу в меню «Забеги».');
    if (range.getSheet().getName()!==TEAM_SHEETS.contacts[0]) throw Error('Откройте лист «Обращения гостей», нажмите ячейку нужного обращения и повторите команду из меню «Забеги».');
    if (range.getRow()<2) throw Error('В выделение попал заголовок. Выберите ячейку обращения начиная со второй строки, например G2.');
    if (range.getNumRows()>10) throw Error('Выделено больше 10 строк. Нажмите одну ячейку нужного обращения или выделите до 10 строк без заголовка; весь столбец выбирать не нужно.');
    const selected=range.getSheet().getRange(range.getRow(),1,range.getNumRows(),11).getValues();
    if (!selected.some(row=>row[6]==='К передаче')) throw Error('В выбранных строках нет обращений со статусом «К передаче». Установите его в столбце G и повторите команду.');
    const sheet=range.getSheet(),config=teamProposalBridgeConfig_(),index=[];
    let complete=false;
    for(let page=1;page<=20;page++) {
      const batch=teamProposalGitHub_(config,'get','/issues?state=all&per_page=100&page='+page);
      if (!Array.isArray(batch)) throw Error('Не удалось проверить существующую очередь GitHub.');
      index.push(...batch);if(batch.length<100){complete=true;break;}
    }
    if (!complete) throw Error('Очередь GitHub превышает предел проверки. Передача остановлена без новых Issues.');
    let sent=0;
    for(let n=range.getRow();n<range.getRow()+range.getNumRows();n++) {
      const row=sheet.getRange(n,1,1,11).getValues()[0];
      if (row[6]!=='К передаче') continue;
      const item=teamContactPublic_(row),prefix='<!-- calendar-contact:v1 '+item.id+' ';
      const matches=index.filter(v=>(v.body||'').startsWith(prefix));
      if (matches.length>1 || (matches[0] && (matches[0].user?.login!==config.repo.split('/')[0] || !matches[0].body.startsWith(item.marker)))) throw Error('Обращение уже передавалось с другим текстом. Проверьте GitHub, повтор не создан.');
      const issue=matches[0]||teamProposalGitHub_(config,'post','/issues',{title:item.title,body:item.body});
      if (!Number.isInteger(issue.number) || issue.number<=0 || issue.html_url!=='https://github.com/'+config.repo+'/issues/'+issue.number) throw Error('Не удалось подтвердить передачу. Повтор проверьте той же командой.');
      if (!matches.length) index.push(issue);
      sheet.getRange(n,9).setValue(issue.html_url);sheet.getRange(n,7).setValue('Передано');SpreadsheetApp.flush();sent++;
    }
    return 'Передано обращений: '+sent+'. Контакты для ответа не публиковались.';
  });
}
