"""Find explicitly labelled event regulations, never arbitrary document links."""

import re
from urllib.parse import urljoin, urlsplit, urlunsplit, quote
from bs4 import BeautifulSoup


def clean_url(url,base=''):
    value=urlsplit(urljoin(base,url))
    if (value.scheme!='https' or not value.hostname or value.username or value.password
            or value.port not in (None,443)):
        raise ValueError('Regulation URL must use public HTTPS without credentials')
    return urlunsplit((value.scheme,value.netloc,quote(value.path,safe="/%:@!$&'()*+,;=-._~"),
                       quote(value.query,safe="%=&:/?+@!$'()*+,;=-._~"),''))


def page_links(data,url,*,excluded_prefixes=()):
    page=BeautifulSoup(data,'html.parser');links={}
    for node in page.select('script,style,template,noscript'):
        node.decompose()
    for anchor in page.select('a[href]'):
        label=' '.join(anchor.get_text(' ',strip=True).split())
        if (not re.match(r'^(?:скачать\s+)?(?:положение\b|регламент\b|(?:participation\s+)?regulations?\b|race rules\b)',label,re.I)
                or re.search(r'страхован|персональн|конфиденц|cookie|оферт|членств',label,re.I)):
            continue
        try:target=clean_url(anchor['href'],url)
        except ValueError:continue
        if target==clean_url(url):continue
        candidate=urlsplit(target)
        if any(candidate.hostname==prefix.hostname and candidate.path.startswith(prefix.path)
               for prefix in (urlsplit(clean_url(value)) for value in excluded_prefixes)):continue
        links[target]=dict(url=target,label=label[:200])
    return sorted(links.values(),key=lambda r:r['url'])


def rr_link(payload):
    code,filename=payload.get('termsFileCode'),payload.get('termsFilePath')
    if not isinstance(code,str) or not re.fullmatch(r'[0-9a-fA-F-]{36}',code) or not isinstance(filename,str) or not filename:
        return []
    from urllib.parse import quote
    return [dict(url=f'https://reg.russiarunning.com/file/{code}/{quote(filename,safe="")}/download',label='Положение RussiaRunning')]


def parse_document_page(data,baseline,*,event):
    from pilot.check_sources import require_title,visible_text,make_field,SourceError
    page=BeautifulSoup(data,'html.parser')
    require_title(visible_text(page),event['identity'])
    if not event.get('embedded'):
        links=[dict(url=event['url'],label='Положение на странице организатора')]
    else:
        links=[]
        for node in page.select('iframe[src],object[data],embed[src]'):
            value=node.get('src') or node.get('data')
            try:url=clean_url(value,event['url'])
            except ValueError:continue
            p=urlsplit(url)
            if ((p.hostname in ('drive.google.com','docs.google.com') and re.search(r'/(?:file|document)/d/[\w-]+',p.path))
                    or re.search(r'\.(?:pdf|docx?)$',p.path,re.I)):
                links.append(dict(url=url,label='Встроенное положение'))
        if len({document_key_url['url'] for document_key_url in links})!=1:
            raise SourceError('Embedded regulation is missing or ambiguous')
    return [make_field('regulation_links',links,None,'Текущая ссылка страницы положения')]
