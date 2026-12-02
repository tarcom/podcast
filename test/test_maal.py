"""Vælgeren "Afspil på …" (2026-12-02): ingen Telefonen, og tv'et i stuen kun for et afsnit, der er en
video. Åbner kun listen — intet sendes nogen steder hen.

    scraper/.venv/bin/python test/testproxy.py &
    scraper/.venv/bin/python test/test_maal.py
"""
import os
import sys
import tempfile
import time

from selenium import webdriver
from selenium.webdriver.common.by import By

SHOTS = os.path.join(tempfile.gettempdir(), 'podcast-shots')
os.makedirs(SHOTS, exist_ok=True)
BASE = 'http://localhost:8572/podcast/'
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

try:
    d.get(BASE)
    js("localStorage.setItem('podcast_pref_stuenBrugt', 'true')")  # ellers vises "Afspil på …" ikke
    d.get(BASE)
    wait(lambda: len(d.find_elements(By.CSS_SELECTOR, '.episode')) > 20, 40)
    # det første lydafsnit med en mp3 (ikke tv, ikke torrent)
    raekker = d.find_elements(By.CSS_SELECTOR, '.episode')
    fundet = False
    for r in raekker[:40]:
        txt = r.text
        if 'Torrent' in txt or 'DR TV' in txt or 'Viaplay' in txt:
            continue
        js("arguments[0].scrollIntoView({block: 'center'})", r)
        r.find_element(By.CSS_SELECTOR, '.ep-text').click()
        knap = wait(lambda: next((b for b in d.find_elements(By.CSS_SELECTOR, '.ep-actions button') if 'Afspil på' in b.text), None), 5)
        if knap:
            titel = r.find_element(By.CSS_SELECTOR, 'strong').text
            fundet = True
            break
        d.find_element(By.TAG_NAME, 'body').send_keys('')  # Esc
        time.sleep(0.5)
    ok(fundet, 'et lydafsnit med "Afspil på …"')
    if fundet:
        knap.click()
        navne = wait(lambda: [b.find_element(By.TAG_NAME, 'b').text for b in d.find_elements(By.CSS_SELECTOR, '.maal-liste button')]
                     if not d.find_elements(By.XPATH, "//*[contains(text(), 'Leder efter')]") else None, 20)
        print(f'     {titel[:50]!r}: {navne}')
        d.save_screenshot(os.path.join(SHOTS, '50-maal.png'))
        ok(navne and 'Telefonen' not in navne, 'Telefonen er ikke i listen')
        ok(navne and "Tv'et i stuen" not in navne, "tv'et i stuen er ikke med for et lydafsnit")
        ok(navne and 'Hele huset' in navne, 'Hele huset er med')
        ok(navne and not any(n in navne for n in ('Home mini køkken', "Lea's værelse")), 'køkkenets Mini og Leas værelse er væk')
    fejl = [e['message'] for e in d.get_log('browser') if e['level'] == 'SEVERE']
    ok(not fejl, f'ingen fejl i konsollen {fejl[:2]}')
finally:
    d.quit()

antal = sum(1 for o, _ in RESULT if not o)
print(f'\n{len(RESULT) - antal}/{len(RESULT)} OK')
sys.exit(1 if antal else 0)
