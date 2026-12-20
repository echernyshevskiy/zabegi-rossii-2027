"""Карта мира: проекция, разрез в Беринговом проливе, вид России и ленивые контуры стран."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

WORK = Path(__file__).resolve().parents[1]


def constant(js, name):
    return json.loads(re.search(r'const ' + re.escape(name) + r'=(.*?);\n', js, re.S)[1])


def path_xs(geometry):
    """Абсолютные x всех точек контура, записанного относительными шагами."""
    xs = []
    for ring in re.findall(r'M[^Mz]+z', geometry):
        start, steps = ring[1:-1].split('l')
        x = float(re.findall(r'-?[\d.]+', start)[0])
        xs.append(x)
        numbers = [float(n) for n in re.findall(r'-?(?:\d+\.?\d*|\.\d+)', steps)]
        for dx in numbers[::2]:
            x += dx
            xs.append(x)
    return xs


class WorldMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        output = Path(cls.directory.name) / 'index.html'
        result = subprocess.run([sys.executable, '-S', str(WORK/'build_report.py'), '--web-assets', '--output', str(output)],
                                cwd=WORK.parent, capture_output=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        assert result.returncode == 0, result.stderr
        assets = output.parent / 'assets'
        cls.js = next(assets.glob('calendar.*.js')).read_text(encoding='utf-8')
        cls.world_files = list(assets.glob('world.*.js'))
        cls.size = constant(cls.js, '[width,height]')
        cls.box = constant(cls.js, '[worldX,worldY,worldW,worldH]')
        cls.map_files = list(assets.glob('map.*.js'))
        cls.map_source = constant(cls.js, 'mapSource')
        content = cls.map_files[0].read_text(encoding='utf-8')
        base = json.loads(content[len('zabegiMap('):-len(');\n')])
        cls.near = base['near']
        cls.source = constant(cls.js, 'worldSource')
        cls.shapes = dict(base['shapes'])
        cls.races = constant(cls.js, 'races')

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_map_outlines_are_a_separate_file_loaded_after_the_list(self):
        """Контуры регионов и соседних стран — отдельным файлом: список не ждёт карту."""
        self.assertEqual(len(self.map_files), 1)
        self.assertEqual(self.map_source, 'assets/' + self.map_files[0].name)
        self.assertTrue(self.map_files[0].read_text(encoding='utf-8').startswith('zabegiMap({'))
        self.assertNotIn('const shapes=', self.js)
        self.assertNotIn('const nearCountries=', self.js)
        self.assertIn('let shapes=null,nearCountries=null;', self.js)
        # Основной скрипт без контуров стал вдвое легче: контуры — отдельно. Код меряем без данных
        # о стартах: они растут вместе с календарём, для них предел — средний размер одного старта.
        records = re.search(r'const races=(.*?);\n', self.js, re.S)[1]
        self.assertLess(len(self.js) - len(records), 250_000)
        details = next((self.map_files[0].parent).glob('details.*.js')).read_text(encoding='utf-8')
        self.assertLess((len(records) + len(details)) / len(self.races), 2_500)
        self.assertGreater(len(self.map_files[0].read_text(encoding='utf-8')), 300_000)
        html = (WORK/'report.template.html').read_text(encoding='utf-8')
        draw = html[html.index('function drawMap() {'):html.index('function drawBase() {')]
        # Карта не рисуется без контуров: показывает надпись и ждёт файл.
        self.assertLess(draw.index("if (mapState!=='ready') {loadMap();showMapLoading();return;}"), draw.index('drawBase();'))
        self.assertIn('id="map-loading"', html)
        # Фоновая загрузка — в самом конце основного скрипта, после того как список готов.
        tail = html[html.rindex("get('catalog-view-controls').removeAttribute('inert');"):html.rindex('</script>')]
        self.assertIn('requestIdleCallback(loadMap,{timeout:2000})', tail)

    def test_far_countries_are_a_separate_file_loaded_on_demand(self):
        self.assertEqual(len(self.world_files), 1)
        self.assertEqual(self.source, 'assets/' + self.world_files[0].name)
        content = self.world_files[0].read_text(encoding='utf-8')
        self.assertTrue(content.startswith('zabegiWorld(['))
        far = json.loads(content[len('zabegiWorld('):-len(');\n')])
        codes = {row[0] for row in far}
        self.assertTrue({'CAN', 'AUS', 'BRA'} <= codes)
        self.assertNotIn('ATA', codes | {row[0] for row in self.near})
        # Россия в файле мира — только общий контур для масштаба мира; вблизи её рисуют регионы.
        self.assertEqual([row[0] for row in far].count('RUS'), 1)
        self.assertNotIn('RUS', {row[0] for row in self.near})
        self.assertFalse(codes & {row[0] for row in self.near})

    def test_home_view_keeps_every_start_and_shows_neighbours(self):
        width, height = self.size
        self.assertAlmostEqual(width / height, 2.08, delta=.01)
        # Вид России держит все российские старты; зарубежные видны при отдалении.
        points = [race['xy'] for race in self.races if race['xy'] and 'abroad' not in race]
        self.assertGreater(len(points), 100)
        for x, y in points:
            self.assertTrue(0 < x < width and 0 < y < height, (x, y))
        near = {row[0] for row in self.near}
        self.assertTrue({'KAZ', 'FIN', 'CHN', 'UKR'} <= near, near)

    def test_phone_view_is_closer_and_keeps_every_start(self):
        left, top, w = constant(self.js, 'phoneView')
        width, height = self.size
        h = w * height / width
        self.assertTrue(0 < left and 0 < top and w < .85 * width and abs(top + h - height) < .5)
        for race in self.races:
            if race['xy'] and 'abroad' not in race:
                x, y = race['xy']
                self.assertTrue(left + 20 < x < left + w and top < y < height, (race['name'], x, y))

    def test_world_is_cut_in_the_bering_strait(self):
        world_x, world_y, world_w, world_h = self.box
        width, height = self.size
        self.assertTrue(world_x <= 0 and world_y <= 0 and world_x + world_w >= width and world_y + world_h >= height)
        chukotka = path_xs(self.shapes['CHU'])
        # Западные Алеутские острова лежат за 180° и остаются справа, у Камчатки, поэтому
        # США попадают в ближние страны; сама Аляска и материк — у левого края мира.
        usa = path_xs(dict((row[0], row[2]) for row in self.near)['USA'])
        # Чукотка — у правого края мира вместе с Россией, Аляска — слева.
        self.assertGreater(max(chukotka), width - 60)
        self.assertLess(max(chukotka), world_x + world_w)
        self.assertLess(min(usa), world_x + 200)
        self.assertGreater(min(usa), world_x)
        self.assertGreater(sum(x < 0 for x in usa), .9 * len(usa))

    def test_regions_fade_out_towards_world_scale(self):
        html = (WORK/'report.template.html').read_text(encoding='utf-8')
        css = (WORK/'territory.css').read_text(encoding='utf-8')
        self.assertIn('const detail=Math.round(limit((2*width-w)/width,0,1)*100)/100;', html)
        self.assertIn("activate(path,()=>regionDetail>0?setRegion(code):showRussia());", html)
        self.assertIn("if (code==='RUS') get('outline')", html)
        self.assertIn('fill: color-mix(in srgb, var(--region-fill) calc(var(--regions, 1) * 100%), var(--map-country));', css)
        self.assertIn('#map.world-scale .region:not(.selected):not(:focus-visible) { fill: var(--map-country); stroke-opacity: 0; }', css)

    def test_page_stays_in_the_world_and_loads_it_in_background_after_the_map(self):
        html = (WORK/'report.template.html').read_text(encoding='utf-8')
        # Выход за вид России загружает контуры сразу (если ещё не скачаны) и показывает надпись о загрузке.
        self.assertIn('beyondRussia=view.x<-.01||view.y<-.01||view.x+view.w>width+.01||view.y+view.h>height+.01;\n'
                      '  if (beyondRussia) loadWorld();\n  showWorldLoading();', html)
        self.assertIn("get('world-loading').hidden=!(beyondRussia&&worldState==='loading');", html)
        self.assertIn('id="world-loading"', html)
        # В фоне контуры качаются только после первой отрисовки карты, а не при открытии страницы.
        draw = html[html.index('function drawMap() {'):html.index('function drawBase() {')]
        self.assertLess(draw.index('drawBase();'), draw.index('prefetchWorld();'))
        self.assertIn('requestIdleCallback(loadWorld', html)
        self.assertIn("view={x:fit(x,w,worldX,worldW),y:fit(y,h,worldY,worldH),w,h};", html)


if __name__ == '__main__':
    unittest.main()
