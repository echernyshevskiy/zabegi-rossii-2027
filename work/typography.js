// Неразрывные пробелы по правилам русской типографики: короткое слово, число или знак
// не остаётся один в конце или начале строки. Меняется только вид пробела, текст тот же.
const Typography=(()=>{
  const NB='\u00a0';
  // Начало слова: начало строки, пробел (в том числе уже неразрывный) или открывающий знак.
  // Знаки, которых нет в шрифте страницы (их нет и в текстах), — кодами: проверка шрифта их не требует.
  const extra=String.fromCharCode(0x201e,0x2116,0xa7);
  const before='(?:^|[\\s(«'+extra[0]+'"\\[])';
  const rules=[
    // Разряды больших чисел: «19 400», «10 000».
    /(?<=\d) (?=\d{3}(?!\d))/g,
    // Число и то, что к нему относится: «27 км», «1 января», «215 €», «5 %», «2027 года».
    /(?<=\d) (?=[^\s\d—–\-·|,.;:!?)»])/gu,
    // Знаки номера и параграфа (U+2116, U+00A7) с числом.
    new RegExp('(?<=['+extra.slice(1)+']) (?=\\d)','g'),
    // Предлоги, союзы и частицы из одной-двух букв и короткие предлоги: «в Москве», «и бег», «до 29 декабря».
    // Аббревиатуры прописными («ЦБ», «РФ») — не предлоги, их не трогаем.
    new RegExp('(?<='+before+'(?:[а-яё]{1,2}|[А-ЯЁ][а-яё]?|(?:[Бб]ез|[Дд]ля|[Нн]ад|[Пп]од|[Пп]ри|[Пп]ро|[Ии]зо|[Оо]бо|[Оо]то))) (?=\\S)','gu'),
    // Знак «около» с числом: «≈ 19 400 ₽».
    /(?<=[≈~]) (?=\d)/g,
    // Частицы после слова: «так же», «он ли», «если бы».
    /(?<=\S) (?=(?:же|ли|бы|ль)(?![а-яё\d]))/u,
    // Тире не начинает строку: «Москва — Казань», «500 м – 50 км».
    / (?=[—–](?:\s|$))/g,
    // Инициалы и сокращения: «А. С. Пушкин», «г. Москва», «т. е.», «ул. Ленина».
    new RegExp('(?<='+before+'(?:[А-ЯЁ]|г|гг|ул|пос|пр|д|с|им|оз|т|ст)\\.) (?=[А-Яа-яЁё\\d])','gu'),
  ];
  // Все правила — одним проходом: каждое находит обычный пробел, который надо заменить.
  const pattern=new RegExp(rules.map(rule=>'(?:'+rule.source+')').join('|'),'gu');
  function text(value) {
    if (typeof value!=='string'||!value.includes(' ')) return value;
    return value.replace(pattern,NB);
  }
  // Готовый фрагмент страницы: все текстовые узлы, кроме кода, полей ввода, списков выбора,
  // подписей рисунков и блоков except (селектор): их страница обрабатывает сама.
  const skipTags=new Set(['script','style','textarea','select','option','pre','code','text','tspan','title','desc']);
  function tree(root,except='') {
    // Без except — простой обход текста: он в разы быстрее проверки каждого элемента
    // (строка списка выводится при каждой смене фильтра). С except блок отбрасывается целиком.
    const walker=except?document.createTreeWalker(root,NodeFilter.SHOW_ELEMENT|NodeFilter.SHOW_TEXT,
      {acceptNode:node=>node.nodeType===Node.TEXT_NODE?NodeFilter.FILTER_ACCEPT:
        node.matches(except)?NodeFilter.FILTER_REJECT:NodeFilter.FILTER_SKIP}):
      document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
    for (let node=walker.nextNode();node;node=walker.nextNode()) {
      if (skipTags.has(node.parentNode.localName)) continue;
      const value=text(node.data);
      if (value!==node.data) node.data=value;
    }
  }
  return {text,tree};
})();
