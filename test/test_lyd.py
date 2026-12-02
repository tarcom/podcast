"""Fanen Lyd (Hele huset og spaen) i headless Chrome mod test/testproxy.py og den rigtige tv-helper.

Kun handlinger, der ikke kan høres: lydstyrken på et Sonos-rum, der ikke spiller, to trin ned og
tilbage, og lydløs til og fra på samme rum. Huset startes og stoppes IKKE, og balancen røres ikke
(Music Assistant genstarter afspilningen ved hver ændring).

    python3 test/testproxy.py &      # serverer web/dist på http://localhost:8572/podcast/
    python3 test/test_lyd.py
"""
import json
import os
import sys
import tempfile
import time
import urllib.request

from selenium import webdriver
from selenium.webdriver.common.by import By

SHOTS = os.path.join(tempfile.gettempdir(), 'podcast-shots')
os.makedirs(SHOTS, exist_ok=True)
BASE = 'http://localhost:8572/podcast/'
TV = 'http://192.168.1.85:8097'
RESULT = []


def ok(cond, msg):
    RESULT.append((bool(cond), msg))
    print(('OK   ' if cond else 'FEJL ') + msg, flush=True)


def wait(fn, timeout=15, step=0.25):
    t = time.time() + timeout
    while time.time() < t:
        try:
            v = fn()
            if v:
                return v
        except Exception:
            pass
        time.sleep(step)
    return None


def hus():
    with urllib.request.urlopen(TV + '/api/hus', timeout=20) as r:
        return json.load(r)


def zone(st, i):
    return next(z for z in st['zoner'] if z['id'] == i)


opts = webdriver.ChromeOptions()
opts.add_argument('--headless=new')
opts.add_argument('--user-data-dir=' + tempfile.mkdtemp(prefix='podtest-'))
opts.add_argument('--mute-audio')
opts.add_experimental_option('mobileEmulation', {
    'deviceMetrics': {'width': 412, 'height': 915, 'pixelRatio': 2.0},
    'userAgent': 'Mozilla/5.0 (Linux; Android 16; SM-F9600) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Mobile Safari/537.36',
})
opts.set_capability('goog:loggingPrefs', {'browser': 'ALL'})
d = webdriver.Chrome(options=opts)
js = d.execute_script


def knap(selector, tekst):
    return next(b for b in d.find_elements(By.CSS_SELECTOR, selector) if tekst in b.text)


def tryk(el):
    # midt på skærmen først — ellers ligger knappen under bundmenuen
    js("arguments[0].scrollIntoView({block: 'center'})", el)
    time.sleep(0.3)
    el.click()


def raekke(navn):
    return next(r for r in d.find_elements(By.CSS_SELECTOR, '.hus-raekke')
                if r.find_element(By.CSS_SELECTOR, '.hus-navn b').text == navn)


def saet_skyder(el, v):
    # React styrer input'et: værdien sættes med den indbyggede setter, og 'input' sendes
    js("""const el = arguments[0];
          Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, String(arguments[1]));
          el.dispatchEvent(new Event('input', {bubbles: true}));""", el, v)


try:
    foer = hus()
    print(f"     før: {foer['kanal']} spiller={foer['spiller']} "
          f"{[(z['id'], z['lydstyrke'], z['med'], z['mute']) for z in foer['zoner']]}")
    d.get(BASE)
    wait(lambda: len(d.find_elements(By.CSS_SELECTOR, '.episode')) > 20, 40)
    knap('nav.tabs button', 'Lyd').click()
    kort = wait(lambda: d.find_elements(By.CSS_SELECTOR, '.lyd-kort.hus .hus-raekke'), 20)
    ok(kort, 'kortet Hele huset med rummene vises')
    ok(wait(lambda: d.find_elements(By.CSS_SELECTOR, '.lyd-kort.spa'), 10), 'kortet Spaen vises')
    ok(not d.find_elements(By.CSS_SELECTOR, '.lyd-kort.sonos, .lyd-kort.radio'), 'de gamle Sonos- og radiokort er væk')
    time.sleep(1.5)
    d.save_screenshot(os.path.join(SHOTS, '40-lyd.png'))

    top = d.find_element(By.CSS_SELECTOR, '.lyd-kort.hus .lyd-tekst b').text
    ok(top == foer['kanal'] or top == hus()['kanal'], f"toppen viser {top!r}")
    radio = [b.text for b in d.find_elements(By.CSS_SELECTOR, '.lyd-kort.hus .lyd-chips')[0].find_elements(By.CSS_SELECTOR, 'button')]
    ok(len(radio) == 6 and 'P4 Nord' in radio, f'radiokanalerne: {radio}')
    pl = [b.text for b in d.find_elements(By.CSS_SELECTOR, '.lyd-kort.hus .lyd-chips')[1].find_elements(By.CSS_SELECTOR, 'button')]
    ok(pl == [p['navn'] for p in foer['playlister']], f'playlisterne: {pl}')
    navne = [b.text for b in d.find_elements(By.CSS_SELECTOR, '.hus-raekke .hus-navn b')]
    ok(navne == [z['navn'] for z in foer['zoner']], f'rummene: {navne}')
    bal = d.find_elements(By.CSS_SELECTOR, '.hus-balance button')
    ok(bal and (bal[0].text.startswith(('V', 'H')) or bal[0].text == 'midt'), f"balancen under Stuen: {bal[0].text if bal else None!r}")
    niveau = d.find_element(By.CSS_SELECTOR, '.lyd-kort.hus .lyd-niveau b').text
    ok(niveau not in ('', '–') or not foer['noget'], f'samlet lydstyrke {niveau}')

    # --- lydløst: et Sonos-rum, der ikke spiller ---
    z0 = zone(foer, 'stue_sonos')
    if z0['online'] and not z0['spiller'] and z0['lydstyrke'] is not None:
        v0 = z0['lydstyrke']
        r = raekke('Stue (Sonos)')
        skyder = r.find_element(By.CSS_SELECTOR, 'input.hus-skyder')
        saet_skyder(skyder, v0 - 2)
        ok(wait(lambda: zone(hus(), 'stue_sonos')['lydstyrke'] == v0 - 2, 10, 0.5), f'Stue (Sonos) skruet ned til {v0 - 2}')
        saet_skyder(skyder, v0)
        ok(wait(lambda: zone(hus(), 'stue_sonos')['lydstyrke'] == v0, 10, 0.5), f'og tilbage til {v0}')
        ok(wait(lambda: raekke('Stue (Sonos)').find_element(By.CSS_SELECTOR, '.hus-tal').text == str(v0), 10), 'tallet i rækken følger med')
        m0 = z0['mute']
        tryk(raekke('Stue (Sonos)').find_element(By.CSS_SELECTOR, '.hus-mute'))
        ok(wait(lambda: zone(hus(), 'stue_sonos')['mute'] != m0, 10, 0.5), 'lydløs slået til')
        ok(wait(lambda: 'on' in raekke('Stue (Sonos)').find_element(By.CSS_SELECTOR, '.hus-mute').get_attribute('class').split() != m0, 10),
           'knappen viser det')
        tryk(raekke('Stue (Sonos)').find_element(By.CSS_SELECTOR, '.hus-mute'))
        ok(wait(lambda: zone(hus(), 'stue_sonos')['mute'] == m0, 10, 0.5), 'og fra igen')
    else:
        print('     Stue (Sonos) spiller eller er slukket: lydstyrke og lydløs afprøves ikke')

    fejl = [e['message'] for e in d.get_log('browser') if e['level'] == 'SEVERE']
    ok(not fejl, f'ingen fejl i konsollen {fejl[:2]}')
finally:
    d.quit()

antal = sum(1 for o, _ in RESULT if not o)
print(f'\n{len(RESULT) - antal}/{len(RESULT)} OK')
sys.exit(1 if antal else 0)
