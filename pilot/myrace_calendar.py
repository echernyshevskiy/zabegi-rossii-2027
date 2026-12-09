"""Read the public calendar and follow only its explicit bounded next links."""

from urllib.parse import urljoin, urlsplit
from bs4 import BeautifulSoup


URL = 'https://myrace.info/events'


def collect(first, load, *, max_pages=10, max_bytes=5_000_000):
    pages=[];total=0;raw=first
    for number in range(1,max_pages+1):
        total+=len(raw)
        if not raw.strip() or total>max_bytes:
            raise ValueError('MyRace calendar is empty or exceeds the collection limit')
        page=BeautifulSoup(raw,'html.parser')
        grids=page.select('.events-grid')
        if not grids or not page.select('.events-grid a.event-tile[href]'):
            raise ValueError('MyRace calendar grid is missing')
        pages.extend(str(grid) for grid in grids)
        links=page.select('.page-item.next:not(.disabled) a[href]')
        if not links:
            return '\n'.join(pages).encode('utf-8')
        if len(links)!=1:
            raise ValueError('MyRace next calendar page is ambiguous')
        target=urljoin(URL,links[0]['href']);parsed=urlsplit(target)
        if (parsed.scheme!='https' or parsed.netloc!='myrace.info' or parsed.path!='/events'
                or parsed.query!=f'page={number+1}' or parsed.fragment):
            raise ValueError('MyRace next calendar page is outside the reviewed route')
        if number==max_pages:
            raise ValueError('MyRace calendar exceeds the page limit')
        raw=load(target)


def cards(page):
    """Yield card identity and explicit dates; never infer a year from headings."""
    for card in page.select('#items a.events-list__item[href], .events-grid a.event-tile[href]'):
        if 'event-tile' in card.get('class',[]):
            meta=card.select('.event-tile-meta')
            if len(meta)!=2:
                raise ValueError('MyRace calendar tile metadata changed')
            parts=meta[0].get_text(' ',strip=True).split(' · ',1)
            if len(parts)!=2:
                continue
            when,place=parts
            kinds=meta[1].get_text(' ',strip=True).split(' · ')
            kind=next((s for s in kinds if s.casefold() in
                       ('бег','running','road running','трейл','trail','trail running')),'')
            heading=card.select_one('.event-tile-name')
            name=heading.get_text(' ',strip=True) if heading else ''
        else:
            def text(selector):
                node=card.select_one(selector)
                return node.get_text(' ',strip=True) if node else ''
            when,place,kind=text('.date'),text('.flag'),text('.type')
            heading=card.select_one('h2')
            name=' '.join(heading.find_all(string=True,recursive=False)) if heading else ''
        yield card['href'],when,name,place,kind
