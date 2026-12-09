// Только владелец/таймер. Не вызывается из публичных doGet/doPost.
const TEAM_PROPOSAL_BRIDGE_HEADERS = ['Номер заявки', 'Снимок', 'GitHub Issue', 'Ссылка', 'Состояние', 'Проверено', 'Ошибка'];
function teamProposalBridgeConfig_() {
  const p = teamProps_(), repo = p.getProperty('TEAM_GITHUB_REPO'), token = p.getProperty('TEAM_GITHUB_TOKEN');
  if (!repo || !/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo) || !token || /\s/.test(token)) {
    throw Error('Задайте TEAM_GITHUB_REPO и TEAM_GITHUB_TOKEN в свойствах скрипта.');
  }
  return {repo, token};
}
function teamProposalGitHub_(config, method, path, data) {
  const options = {method, muteHttpExceptions:true, followRedirects:false,
    headers:{Authorization:'Bearer '+config.token, Accept:'application/vnd.github+json', 'X-GitHub-Api-Version':'2022-11-28'}};
  if (data !== undefined) { options.contentType='application/json';options.payload=JSON.stringify(data); }
  let response;
  try { response=UrlFetchApp.fetch('https://api.github.com/repos/'+config.repo+path,options); }
  catch (_) { const e=Error('Не выполнен запрос GitHub');e.bridgeCode='fetch_failed';throw e; }
  const status=response.getResponseCode();
  if (status<200 || status>=300) {
    const e=Error('GitHub HTTP '+status);e.bridgeCode='github_http';e.httpStatus=status;throw e;
  }
  try { return JSON.parse(response.getContentText()); }
  catch (_) { const e=Error('Неверный ответ GitHub');e.bridgeCode='invalid_json';throw e; }
}
function teamProposalBridgeDiagnostic_(stage,error) {
  const labels={validate:'проверка полей заявки',list:'чтение Issues',create:'создание Issue',save:'сохранение ссылки в таблице',status:'обновление статуса',match:'сопоставление заявки с Issue',publication:'проверка публикации'};
  const prefix='Этап: '+(labels[stage]||'синхронизация')+'. ';
  if (error && error.bridgeCode==='github_http') {
    const hints={401:'Токен недействителен или истёк. Замените TEAM_GITHUB_TOKEN.',
      403:'Проверьте Issues: Read and write, доступ токена к этому репозиторию и ограничения GitHub.',
      404:'Проверьте TEAM_GITHUB_REPO и выбранный репозиторий в настройках токена.',
      410:'Проверьте, включены ли Issues в репозитории.',
      422:'GitHub отклонил поля запроса. Требуется проверка интеграции.',
      429:'Ограничение частоты GitHub. Сохраните заявку и повторите позже.'};
    const status=Number(error.httpStatus);
    return prefix+'GitHub HTTP '+(Number.isInteger(status)?status:'?')+'. '+(hints[status]||'GitHub не выполнил запрос. Повторите позже.');
  }
  if (error && error.bridgeCode==='fetch_failed') return prefix+'Не выполнен внешний запрос. Проверьте разрешения Apps Script на внешние запросы и повторите позже.';
  if (error && error.bridgeCode==='invalid_json') return prefix+'GitHub вернул ответ неизвестного формата.';
  if (error && error.bridgeCode==='publication_unavailable') return prefix+'Подтверждение на публичном сайте пока недоступно. Статус заявки сохранён; повторите позже.';
  if (stage==='validate') return prefix+'Проверьте номер заявки, название, место, дату с 2027, полную ссылку и тип забега.';
  if (stage==='save' || stage==='status') return prefix+'Проверьте доступ к таблице и повторите; существующий Issue будет найден без создания дубля.';
  if (stage==='match') return prefix+'Проверьте дубли, автора или изменение заявки после первой отправки.';
  return prefix+'Не удалось завершить действие. Заявка сохранена; повторите позже.';
}
function diagnoseTeamProposalBridge() {
  const config=teamProposalBridgeConfig_();
  let stage='list';
  try {
    const repo=teamProposalGitHub_(config,'get','');
    if (repo.full_name!==config.repo || !repo.has_issues) throw Error('Issues недоступны');
    teamProposalGitHub_(config,'get','/issues?state=all&per_page=1');
    const message='Репозиторий и чтение Issues доступны. Право создания не проверялось: тестовый Issue не создавался. Запустите syncTeamProposalIssues для реальной заявки.';
    console.log(message);return message;
  } catch (error) { const message=teamProposalBridgeDiagnostic_(stage,error);console.log(message);return message; }
}
function teamProposalBridgeSheet_(book) {
  const sheet=book.getSheetByName('GitHub заявок') || book.insertSheet('GitHub заявок');
  if (!sheet.getLastRow()) sheet.getRange(1,1,1,7).setValues([TEAM_PROPOSAL_BRIDGE_HEADERS]);
  if (JSON.stringify(sheet.getRange(1,1,1,7).getValues()[0])!==JSON.stringify(TEAM_PROPOSAL_BRIDGE_HEADERS)) throw Error('Проверьте заголовки листа «GitHub заявок».');
  sheet.setFrozenRows(1);sheet.getRange(1,1,1,7).setFontWeight('bold');
  const protection=sheet.getProtections(SpreadsheetApp.ProtectionType.SHEET).find(p=>p.getDescription()==='Забеги: GitHub заявок') || sheet.protect().setDescription('Забеги: GitHub заявок');
  protection.setWarningOnly(true);protection.setUnprotectedRanges([]);
  return sheet;
}
function enableTeamProposalBridge() {
  teamProposalBridgeConfig_();
  // Проверяем доступ до включения таймера. Содержимое таблицы не отправляется.
  const config=teamProposalBridgeConfig_(), repo=teamProposalGitHub_(config,'get','');
  if (repo.full_name!==config.repo || !repo.has_issues) throw Error('Проверьте репозиторий и включение Issues.');
  teamLocked_(()=>teamProposalBridgeSheet_(teamBook_()));
  const triggers=ScriptApp.getProjectTriggers().filter(t=>t.getHandlerFunction()==='syncTeamProposalIssues');
  if (!triggers.length) ScriptApp.newTrigger('syncTeamProposalIssues').timeBased().everyMinutes(15).create();
  return 'Передача заявок включена. Запустите syncTeamProposalIssues для первой проверки.';
}
function disableTeamProposalBridge() {
  for (const t of ScriptApp.getProjectTriggers()) if (t.getHandlerFunction()==='syncTeamProposalIssues') ScriptApp.deleteTrigger(t);
  return 'Таймер отключён. Заявки и ссылки сохранены.';
}
function teamProposalPayload_(row) {
  const text=v=>String(v==null?'':v).replace(/^'/,'').trim();
  const data={name:text(row[4]),place:text(row[5]),date:text(row[6]),source:text(row[7]),type:text(row[8]),details:text(row[9])};
  const id=text(row[0]);
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(id)) throw Error('Некорректный номер заявки');
  // Повторно применяем ограничения публичной формы; ник/участник/ключ не входят в данные.
  teamProposalRequest_({protocol:TeamCore.protocol,key:'0'.repeat(64),requestId:id,action:'proposal',data});
  const digest=teamHash_(JSON.stringify(data),'github-proposal-v1');
  const marker='<!-- race-proposal:v1 '+id+' '+digest+' -->';
  const body=marker+'\n\nЗаявка участника, а не подтверждённые сведения. Нужна проверка организатора и отсутствия дубля.\n\n'+
    '```json\n'+JSON.stringify(data,null,2).replace(/`/g,'\\u0060').replace(/</g,'\\u003c')+'\n```\n\n'+
    'Автоматическая проверка работает без ИИ. Публикация нового старта требует редакторского PR.\n';
  return {id,digest,marker,title:'[Заявка] '+data.name,body};
}
function teamProposalMarkReview_(sheet,row,id) {
  teamLocked_(()=>{
    const current=sheet.getRange(row,1,1,13).getValues()[0];
    if (current[0]===id && current[10]==='Новое') sheet.getRange(row,11).setValue('На проверке');
  });
}
function teamProposalReceiptKey_(value) {
  const keys=['issue','request_id','proposal_digest','race_id','pr','commit','race_name','introduced_race_hash'];
  if (!value || Object.keys(value).sort().join('|')!==keys.slice().sort().join('|') ||
      !['issue','race_id','pr'].every(k=>Number.isSafeInteger(value[k]) && value[k]>0) ||
      !/^[a-f0-9-]{36}$/.test(value.request_id) || !/^[a-f0-9]{64}$/.test(value.proposal_digest) ||
      !/^[a-f0-9]{64}$/.test(value.introduced_race_hash) || !/^[a-f0-9]{40}$/.test(value.commit) ||
      typeof value.race_name!=='string' || !value.race_name || value.race_name.length>200) return null;
  return JSON.stringify(keys.map(k=>value[k]));
}
function teamProposalPublications_(config) {
  try {
    const [owner,repo]=config.repo.split('/');
    // No Authorization header: credentials are sent only to api.github.com by teamProposalGitHub_.
    const response=UrlFetchApp.fetch('https://'+owner+'.github.io/'+repo+'/proposal-publications.json',
      {method:'get',muteHttpExceptions:true,followRedirects:false,headers:{'Cache-Control':'no-cache'}});
    if (response.getResponseCode()!==200 || response.getContentText().length>500000) throw Error('receipt unavailable');
    const data=JSON.parse(response.getContentText());
    if (data.version!==1 || !Array.isArray(data.publications) || data.publications.some(v=>!teamProposalReceiptKey_(v))) throw Error('receipt format');
    return data.publications;
  } catch (_) { const error=Error('Publication unavailable');error.bridgeCode='publication_unavailable';throw error; }
}
function teamProposalFinishPublished_(config,sheet,row,item,saved,publications) {
  const matches=publications.filter(v=>v.request_id===item.id && v.proposal_digest===item.digest && v.issue===Number(saved[2]));
  if (matches.length!==1) return false;
  const receipt=matches[0],issue=teamProposalGitHub_(config,'get','/issues/'+receipt.issue);
  if (issue.state!=='closed' || !issue.user || issue.user.login!==config.repo.split('/')[0] || !(issue.body||'').startsWith(item.marker)) return false;
  let confirmed=false;
  for (let page=1;page<=20;page++) {
    const comments=teamProposalGitHub_(config,'get','/issues/'+receipt.issue+'/comments?per_page=100&page='+page);
    for (const comment of comments) {
      if (!comment.user || comment.user.login!=='github-actions[bot]') continue;
      const match=(comment.body||'').match(/<!-- proposal-publication:(.+) -->/);
      if (!match) continue;
      try { if (teamProposalReceiptKey_(JSON.parse(match[1]))===teamProposalReceiptKey_(receipt)) confirmed=true; } catch (_) {}
    }
    if (confirmed || comments.length<100) break;
  }
  if (!confirmed) return false;
  return teamLocked_(()=>{
    const current=sheet.getRange(row,1,1,13).getValues()[0];
    if (current[0]!==item.id || teamProposalPayload_(current).digest!==item.digest || current[10]==='Отклонено') return false;
    if (current[10]!=='Добавлено') {
      const [owner,repo]=config.repo.split('/'),existing=String(current[11]||'').replace(/^'/,'');
      const note='Опубликовано: https://'+owner+'.github.io/'+repo+'/ · https://github.com/'+config.repo+'/pull/'+receipt.pr;
      sheet.getRange(row,11,1,2).setValues([['Добавлено',"'"+(existing?existing+'\n':'')+note]]);
      SpreadsheetApp.flush();
    }
    return true;
  });
}
function syncTeamProposalIssues() {
  const config=teamProposalBridgeConfig_();
  // Один мост за раз, но не держим общий lock отметок участников во время HTTP.
  const lock=LockService.getUserLock();
  if (!lock.tryLock(1000)) return 'Синхронизация уже выполняется';
  try {
    const book=teamBook_(), tracker=teamProposalBridgeSheet_(book), sheet=book.getSheetByName(TEAM_SHEETS.proposals[0]);
    if (!sheet) throw Error('Нет листа предложений');
    const rows=sheet.getLastRow()<2?[]:sheet.getRange(2,1,sheet.getLastRow()-1,13).getValues();
    const saved=tracker.getLastRow()<2?[]:tracker.getRange(2,1,tracker.getLastRow()-1,7).getValues();
    let index=null, publications, handled=0, errors=0;
    for (let i=0;i<rows.length && handled<10;i++) {
      const row=rows[i];
      let item, stage='validate', target=saved.findIndex(v=>v[0]===row[0]);
      if (!['Новое','На проверке'].includes(row[10]) && !(row[10]==='Добавлено' && target>=0 && saved[target][2] && saved[target][4]!=='Опубликовано')) continue;
      if (target<0) { target=saved.length;saved.push([row[0],'','','','','','']); }
      try {
        item=teamProposalPayload_(row);
        if (saved[target][1]===item.digest && saved[target][2]) {
          stage='publication';
          if (publications===undefined) publications=teamProposalPublications_(config);
          if (teamProposalFinishPublished_(config,sheet,i+2,item,saved[target],publications)) {
            handled++;saved[target][4]='Опубликовано';saved[target][5]=new Date();saved[target][6]='';
            tracker.getRange(target+2,1,1,7).setValues([saved[target]]);continue;
          }
          if (row[10]==='Добавлено') continue;
          stage='status';
          if (row[10]==='Новое') teamProposalMarkReview_(sheet,i+2,item.id);
          if (saved[target][4]!=='В очереди GitHub') {
            saved[target][4]='В очереди GitHub';saved[target][5]=new Date();saved[target][6]='';
            tracker.getRange(target+2,1,1,7).setValues([saved[target]]);
          }
          continue;
        }
        if (row[10]==='Добавлено') continue;
        handled++;
        // Полный список, а не поисковый индекс GitHub: восстановление после потери ответа POST.
        if (!index) {
          stage='list';
          index=[];
          for (let page=1;;page++) {
            const batch=teamProposalGitHub_(config,'get','/issues?state=all&per_page=100&page='+page);
            index.push(...batch.filter(v=>!v.pull_request));
            if (batch.length<100) break;
            if (page>=20) throw Error('Слишком большой список Issues: требуется проверка владельца');
          }
        }
        const prefix='<!-- race-proposal:v1 '+item.id+' ';
        stage='match';
        const matches=index.filter(v=>(v.body||'').startsWith(prefix));
        if (matches.length>1) throw Error('Два Issues с одним номером заявки');
        let issue=matches[0];
        if (issue && (!issue.user || issue.user.login!==config.repo.split('/')[0])) throw Error('Неверный автор Issue');
        // Изменённую заявку не переписываем поверх уже проведённого разбора.
        if (issue && !issue.body.startsWith(item.marker)) throw Error('Заявка изменена после отправки: проверьте Issue #'+issue.number);
        if (!issue) {
          stage='create';
          issue=teamProposalGitHub_(config,'post','/issues',{title:item.title,body:item.body});
          if (!Number.isInteger(issue.number) || issue.number<=0 || issue.html_url!=='https://github.com/'+config.repo+'/issues/'+issue.number) throw Error('Некорректный ответ GitHub');
          index.push(issue);
        }
        saved[target]=[item.id,item.digest,issue.number,issue.html_url,'В очереди GitHub',new Date(),''];
        stage='save';
        teamEnsureRows_(tracker,target+2);tracker.getRange(target+2,1,1,7).setValues([saved[target]]);SpreadsheetApp.flush();
        // Статус может быть изменён владельцем, пока выполнялся HTTP: перечитываем его.
        stage='status';teamProposalMarkReview_(sheet,i+2,item.id);
      } catch (error) {
        errors++;
        // Ответы GitHub/исключения fetch не пишем: они могут содержать конфиденциальные данные.
        const diagnostic=teamProposalBridgeDiagnostic_(stage,error);
        console.log(diagnostic);
        saved[target][4]='Нужен повтор';saved[target][5]=new Date();saved[target][6]=diagnostic;
        teamEnsureRows_(tracker,target+2);tracker.getRange(target+2,1,1,7).setValues([saved[target]]);
      }
    }
    const summary='Обработано: '+handled+'. Ошибок: '+errors+'.';console.log(summary);return summary;
  } finally { lock.releaseLock(); }
}
