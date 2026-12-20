"""Publish the same calendar as a small document with immutable named assets.

Default builds remain standalone. No runtime bundler, remote CDN or API change.
The head script deliberately stays inline and runs before stylesheet loading.
"""
import base64
import hashlib
import re


EDITORIAL_FIELDS = frozenset({
    'autopilotNotes',
    'sourceBinding',
    'newRaceSource',
    'regulationUrl',
    'priceSource',
    'ascentSource',
    'descriptionSource',
})


def browser_data(value):
    """Copy the calendar payload without fields used only by the collector and editors."""
    if isinstance(value, dict):
        return {key: browser_data(item) for key, item in value.items() if key not in EDITORIAL_FIELDS}
    if isinstance(value, list):
        return [browser_data(item) for item in value]
    return value


def split_web_assets(html, directory):
    assets = directory / 'assets'
    assets.mkdir(parents=True, exist_ok=True)

    def asset(label, suffix, content):
        raw = content.encode('utf-8') if isinstance(content, str) else content
        name = f'{label}.{hashlib.sha256(raw).hexdigest()[:20]}.{suffix}'
        (assets / name).write_bytes(raw)
        return 'assets/' + name

    # This splits our generated document; it is not an HTML sanitizer. HTML tag
    # names are case-insensitive, including unexpected extra script elements.
    styles = re.findall(r'<style>\s*(.*?)</style>', html, re.S | re.I)
    scripts = re.findall(r'<script>\s*(.*?)</script>', html, re.S | re.I)
    if len(styles) != 1 or len(scripts) != 2:
        raise ValueError('Expected one stylesheet, one early script and one calendar script')
    css = styles[0]
    font = re.search(r'data:font/woff2;base64,([A-Za-z0-9+/=]+)', css)
    if not font:
        raise ValueError('Expected the prepared Inter font')
    font_url = asset('inter', 'woff2', base64.b64decode(font[1], validate=True))
    # A stylesheet URL is relative to assets/, while HTML references assets/ explicitly.
    css = css.replace(font[0], font_url.split('/')[-1])
    css_url = asset('calendar', 'css', css)
    html = re.sub(r'<style>.*?</style>', lambda _: f'<link rel="stylesheet" href="{css_url}">', html, count=1, flags=re.S | re.I)
    script_url = asset('calendar', 'js', scripts[1])
    full_scripts = list(re.finditer(r'<script>.*?</script>', html, re.S | re.I))
    main = full_scripts[1]
    tag = (f'<script defer src="{script_url}" '
           'onerror="document.getElementById(\'calendar-load-error\').hidden=false;document.getElementById(\'catalog-loading\').hidden=true"></script>')
    return html[:main.start()] + tag + html[main.end():]
