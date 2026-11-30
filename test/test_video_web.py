"""Afprøver video (vodcasts, Video.tsx) i headless Chrome mod test/testproxy.py (test-enheden claude-test).

Kræver: npm run build, python test/seed_testenhed.py (Store Penge har videoer), og
python test/testproxy.py i baggrunden. Bruger det rigtige YouTube. Rører kun claude-test's
lytning, og "Forkert video?" trykkes IKKE til ende (det er fælles for alle enheder — se
test_vodcast.py). Skærmbilleder i %TEMP%/podcast-shots/video-*.png.

Forløbet: køen viser "▶ Video" → pop-up'en har "Se video" → videoen spiller og gemmer sin plads →
"Lyt i stedet" fortsætter som lyd fra samme sekund → "Se video" i den store afspiller starter fra
lydens sekund → ✕ flytter lyden til videoens sekund → på tværs fylder videoen skærmen → Androids
tilbage-knap lukker → set færdig markerer afsnittet hørt.
"""
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from selenium import webdriver
from selenium.webdriver.common.by import By

SHOTS = os.path.join(tempfile.gettempdir(), 'podcast-shots')
os.makedirs(SHOTS, exist_ok=True)
BASE = f"http://localhost:{os.environ.get('PORT', '8572')}/podcast/"  # PORT=8573 + UDEN: se testproxy.py
API = 'https://aogj.com/podcast/api/index.php'
DEV = 'claude-test'
STORE_PENGE = 5046712
RESULT = []


def ok(cond, msg):
    RESULT.append((bool(cond), msg))
    print(('OK   ' if cond else 'FEJL ') + msg, flush=True)


def wait(fn, timeout=20, step=0.25):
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


def api(action, body=None, **params):
    params['action'] = action
    req = urllib.request.Request(API + '?' + urllib.parse.urlencode(params),
                                 data=json.dumps(body).encode() if body is not None else None,
                                 method='POST' if body is not None else 'GET',
                                 headers={'User-Agent': 'AllDKPodcastsTest/1.0', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def tilstand(ep_id):
    return api('state.get', deviceId=DEV, id=ep_id).get('item') or {}


# Testafsnittet: et Store Penge-afsnit med video. Nulstil dets plads og "hørt" for test-enheden.
koe = api('episodes.newest', deviceId=DEV)['items']
med_video = [e for e in koe if e.get('video_id') and int(e['feed_id']) == STORE_PENGE and int(e['duration_sec']) > 600]
if not med_video:
    sys.exit('Ingen Store Penge-afsnit med video hos claude-test — kør seed_testenhed.py, og lad vodcast.py køre')
EP = med_video[0]
EP_ID, VID = int(EP['episode_id']), EP['video_id']
VDUR = int(EP.get('video_duration_sec') or 0)  # videoens længde; lydfilen er ofte længere (reklamer)
# Med UDEN=video_duration_sec i testproxy'en kender appen ikke videoens længde på forhånd: så står der
# start=0 i adressen, og Video.tsx spoler selv, når YouTube kender længden. Pladsen ved lukning og
# "set færdig" viser, om det skete.
LAENGDE_KENDT = 'video_duration_sec' not in os.environ.get('UDEN', '')
api('state.set', {'deviceId': DEV, 'episodeId': EP_ID, 'feedId': STORE_PENGE, 'positionSec': 0, 'durationSec': 0, 'played': False})
print(f'Testafsnit: {EP["title"]} ({EP_ID}, video {VID})')

opts = webdriver.ChromeOptions()
opts.add_argument('--headless=new')
opts.add_argument('--user-data-dir=' + tempfile.mkdtemp(prefix='podtest-'))
opts.add_argument('--autoplay-policy=no-user-gesture-required')
opts.add_argument('--mute-audio')
opts.add_experimental_option('mobileEmulation', {
    'deviceMetrics': {'width': 412, 'height': 915, 'pixelRatio': 2.0},
    'userAgent': 'Mozilla/5.0 (Linux; Android 16; SM-F9600) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Mobile Safari/537.36',
})
d = webdriver.Chrome(options=opts)
js = d.execute_script


def shot(name):
    d.save_screenshot(os.path.join(SHOTS, 'video-' + name + '.png'))


def raekke():
    for li in d.find_elements(By.CSS_SELECTOR, 'li.episode'):
        if EP['title'][:40] in li.text:
            return li
    return None


def iframe_src():
    f = d.find_elements(By.CSS_SELECTOR, '.video-holder iframe')
    return f[0].get_attribute('src') if f else ''


def start_i(src):
    m = re.search(r'[?&]start=(\d+)', src or '')
    return int(m.group(1)) if m else 0


def lyd():
    return js("const a=document.querySelector('audio'); return a ? {t:a.currentTime, p:a.paused, src:a.getAttribute('src')} : null")


try:
    d.get(BASE)
    li = wait(raekke)
    ok(li, 'testafsnittet står i køen')
    js('arguments[0].scrollIntoView({block:"center"})', li)
    time.sleep(0.5)
    ok('VIDEO' in li.text.upper() and li.find_elements(By.CSS_SELECTOR, '.vid-chip'), 'køen viser "▶ Video" på afsnittet')
    shot('01-koe')

    # pop-up'en
    li.find_element(By.CSS_SELECTOR, '.ep-text').click()
    knap = wait(lambda: d.find_element(By.CSS_SELECTOR, 'button.ghost.video'))
    time.sleep(0.6)  # pop-up'en toner frem
    ok(knap and 'Se video' in knap.get_attribute('textContent'), 'pop-up\'en har "Se video" ved siden af "Afspil"')
    shot('02-popup')

    # se video
    knap.click()
    src = wait(iframe_src)
    ok(src and f'/embed/{VID}' in src, f'YouTube-afspilleren åbner med den rigtige video ({VID})')
    ok(start_i(src) == 0, 'et uhørt afsnit starter forfra')
    ok(wait(lambda: not d.find_elements(By.CSS_SELECTOR, '.video-venter'), 30), 'afspilleren er klar (onReady)')
    ok(not d.find_elements(By.CSS_SELECTOR, '.video-fejl'), 'ingen fejl fra YouTube')
    # Spiller den, gemmer den sin plads hvert 8. sekund.
    gemt = wait(lambda: int(tilstand(EP_ID).get('position_sec') or 0) >= 5, 40, 2)
    pos1 = int(tilstand(EP_ID).get('position_sec') or 0)
    ok(gemt, f'videoen spiller og gemmer sin plads ({pos1} sek.)')
    shot('03-video')

    # Lyt i stedet
    time.sleep(3)
    d.find_element(By.XPATH, "//div[@class='video-knapper']/button[contains(., 'Lyt i stedet')]").click()
    ok(wait(lambda: not d.find_elements(By.CSS_SELECTOR, '.video-bag')), '"Lyt i stedet" lukker videoen')
    l = wait(lambda: (lambda x: x if x and x['src'] and not x['p'] and x['t'] > 0 else None)(lyd()), 20)
    ok(l and l['t'] >= pos1, f'lyden spiller videre fra videoens sted (lyd {l and round(l["t"])} sek. ≥ video {pos1})')
    ok(d.find_elements(By.CSS_SELECTOR, '.mini'), 'mini-afspilleren står med afsnittet')
    time.sleep(4)
    shot('04-lyd')

    # "Se video" i den store afspiller: fra lydens sekund
    d.find_element(By.CSS_SELECTOR, '.mini-aabn').click()
    pille = wait(lambda: d.find_element(By.XPATH, "//button[contains(@class,'pille') and contains(., 'Se video')]"))
    ok(pille, 'den store afspiller har "Se video"')
    shot('05-afspiller')
    lyd_nu = lyd()['t']
    lyd_dur = js("return document.querySelector('audio').duration")
    pille.click()
    src = wait(iframe_src)
    forventet = lyd_nu * VDUR / lyd_dur if VDUR and lyd_dur and LAENGDE_KENDT else 0
    ok(src and abs(start_i(src) - forventet) <= 3,
       f'videoen starter fra lydens sekund, regnet om til videoens tid (start={start_i(src)}, lyd={round(lyd_nu)} af {round(lyd_dur)}, video {VDUR})')
    l = lyd()
    ok(l and l['p'], 'lyden er sat på pause, mens videoen spiller')
    wait(lambda: not d.find_elements(By.CSS_SELECTOR, '.video-venter'), 30)
    time.sleep(10)
    shot('06-video-igen')

    # På tværs: kun videoen
    # Med mobilemulering ændrer et nyt vindue ikke skærmen — det gør Chromes egen emulering.
    def skaerm(b, h, vinkel):
        d.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
            'width': b, 'height': h, 'deviceScaleFactor': 2, 'mobile': True,
            'screenOrientation': {'type': 'landscapePrimary' if vinkel else 'portraitPrimary', 'angle': vinkel}})
    skaerm(915, 412, 90)
    time.sleep(1)
    synlig = js("return getComputedStyle(document.querySelector('.video-top')).display")
    flyd = js("return getComputedStyle(document.querySelector('.video-luk-flyd')).display")
    ramme = js("const r=document.querySelector('.video-ramme').getBoundingClientRect(); return [r.width, r.height]")
    ok(synlig == 'none' and flyd != 'none', 'på tværs skjules alt andet, og ✕ ligger i hjørnet')
    ok(ramme[0] >= 880 and ramme[1] >= 380, f'på tværs fylder videoen skærmen ({ramme[0]:.0f}×{ramme[1]:.0f})')
    shot('07-paa-tvaers')
    skaerm(412, 915, 0)
    time.sleep(1)

    # ✕: lyden flyttes til videoens sekund
    d.find_element(By.CSS_SELECTOR, '.video-top .video-ikon').click()
    ok(wait(lambda: not d.find_elements(By.CSS_SELECTOR, '.video-bag')), '✕ lukker videoen')
    pos2 = int(tilstand(EP_ID).get('position_sec') or 0)
    l = lyd()
    ok(pos2 > lyd_nu + 5, f'videoens plads er gemt ved lukning ({pos2} sek. > {round(lyd_nu)})')
    ok(l and abs(l['t'] - pos2) <= 2 and l['p'], f'lyden står på pause ved videoens sekund (lyd {l and round(l["t"])}, gemt {pos2})')
    shot('08-lukket')

    # Androids tilbage-knap (window.__dkPodTilbage) lukker videoen
    d.find_element(By.CSS_SELECTOR, '.mini-aabn').click()
    wait(lambda: d.find_element(By.XPATH, "//button[contains(@class,'pille') and contains(., 'Se video')]")).click()
    wait(iframe_src)
    ok(js('return window.__dkPodTilbage()') is True, 'tilbage-knappen siger, den har lukket noget')
    ok(wait(lambda: not d.find_elements(By.CSS_SELECTOR, '.video-bag')), 'og videoen er lukket')

    # Set færdig: lyden spoles til de sidste sekunder, og videoen startes derfra (YouTube tager ikke
    # imod spole-kommandoer udefra). Den spiller færdig → afsnittet er hørt.
    slut = js("const a=document.querySelector('audio'); a.currentTime = a.duration - 20; return a.duration")
    time.sleep(1)
    d.find_element(By.CSS_SELECTOR, '.mini-aabn').click()
    wait(lambda: d.find_element(By.XPATH, "//button[contains(@class,'pille') and contains(., 'Se video')]")).click()
    src = wait(iframe_src)
    ok(src and ((VDUR - 30 <= start_i(src) <= VDUR - 3) if LAENGDE_KENDT else start_i(src) == 0),
       f'videoen starter tæt på SIN slutning, ikke efter den (start={start_i(src)}, video {VDUR}, lyd {round(slut)})')
    ok(wait(lambda: not d.find_elements(By.CSS_SELECTOR, '.video-bag'), 60), 'når videoen er set færdig, lukker den')
    print('    adresse:', (src or '')[:120])
    print('    loggen:', [(e['type'], e.get('fra'), e.get('pos')) for e in json.loads(js("return localStorage.getItem('podcast_logg') || '[]'")) if str(e.get('type', '')).startswith(('video', 'afsnit', 'luk'))][-8:])
    ok(wait(lambda: tilstand(EP_ID).get('played_at'), 15), 'og afsnittet er markeret hørt')
    ok(not d.find_elements(By.CSS_SELECTOR, '.mini'), 'lydafspilleren med samme afsnit er lukket')
    li = wait(raekke)
    ok(li and ('HØRT' in li.text.upper() or 'heard' in li.get_attribute('class')), 'køen viser det som hørt')
    shot('09-set-faerdig')

    logs = [x for x in d.get_log('browser') if x.get('level') == 'SEVERE' and 'youtube' not in x.get('message', '').lower()]
    ok(not logs, f'ingen fejl i konsollen fra appen ({len(logs)})')
    for x in logs[:5]:
        print('   ', x['message'][:200])
finally:
    d.quit()
    api('state.set', {'deviceId': DEV, 'episodeId': EP_ID, 'feedId': STORE_PENGE, 'positionSec': 0, 'durationSec': 0, 'played': False})

fejl = [m for g, m in RESULT if not g]
print(f'\n{len(RESULT) - len(fejl)} af {len(RESULT)} tjek OK' + (f' — FEJL: {fejl}' if fejl else ''))
print('Skærmbilleder:', SHOTS)
sys.exit(1 if fejl else 0)
