"""Сохранённый снимок каталога для тестов сборщика (15.12.2026).

Тесты логики раньше читали живые work/races.txt и work/race_details.json. Тогда любое честное
обновление данных (новое время старта, цена) роняло тест, и автоматический PR не мог слиться.
Теперь такие тесты берут каталог из снимка, а живые данные проверяют только тесты целостности
(test_identity_preflight, test_catalogue_contract).

Обновить снимок, когда тест должен увидеть новые данные:
    python -m pilot.catalogue_snapshot --refresh
"""
import argparse
import copy
import gzip
import json
from functools import lru_cache
from pathlib import Path

SNAPSHOT = Path(__file__).resolve().parent / 'tests' / 'fixtures' / 'catalogue-snapshot.json.gz'


@lru_cache(maxsize=1)
def _frozen():
    data = json.loads(gzip.decompress(SNAPSHOT.read_bytes()))
    for race in data.values():
        # JSON превращает числовые ключи в строки; цены по км восстанавливаем, как в живом каталоге.
        race['prices'] = {slot['km']: slot['price'] for slot in race['slots'] if 'price' in slot}
    return data


def load_baselines():
    """Тот же формат, что pilot.check_sources.load_baselines(), но из снимка; каждый вызов — своя копия."""
    return copy.deepcopy(_frozen())


def refresh():
    from pilot.check_sources import load_baselines as live
    data = json.dumps(live(), ensure_ascii=False, sort_keys=True, indent=0).encode('utf-8')
    SNAPSHOT.write_bytes(gzip.compress(data, mtime=0))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--refresh', action='store_true')
    if parser.parse_args().refresh:
        refresh()
