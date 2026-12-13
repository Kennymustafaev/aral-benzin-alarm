#!/usr/bin/env python3
"""Hamburg ARAL Super E10 price alerts from tankpreise.de.

Setup:
  pip install requests beautifulsoup4
  export TELEGRAM_BOT_TOKEN='token_from_BotFather'
  export TELEGRAM_CHAT_ID='your_chat_id'
  python aral_telegram.py

The program must remain running (PC, Raspberry Pi or server).
Optional: CHECK_MINUTES=5, PRICE_LIMIT=1.80, RUN_ONCE=1.
Telegram chat ID: send your bot /start, then visit
https://api.telegram.org/bot<TOKEN>/getUpdates and inspect message.chat.id.
Respect the website's terms and avoid overly frequent requests.
"""
import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = 'https://www.tankpreise.de'
INDEX = BASE + '/tankstellen/aral/in/hamburg'
LIMIT = float(os.getenv('PRICE_LIMIT', '1.80'))
INTERVAL = max(5, int(os.getenv('CHECK_MINUTES', '5'))) * 60
TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
CHAT = os.getenv('TELEGRAM_CHAT_ID', '')
STATE = Path(__file__).with_name('aral_alert_state.json')
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; PersonalFuelPriceNotifier/1.0)'}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')


def get_soup(url):
    response = SESSION.get(url, timeout=25)
    response.raise_for_status()
    return BeautifulSoup(response.text, 'html.parser')


def stations():
    soup = get_soup(INDEX)
    found = {}
    for a in soup.select('a[href]'):
        href = urljoin(BASE, a['href'])
        if re.fullmatch(r'https://www\.tankpreise\.de/tankstellen/[a-f0-9]{5}', href):
            label = a.get_text(' ', strip=True)
            if 'ARAL Tankstelle' in label:
                found[href] = label
    if not found:
        raise RuntimeError('No ARAL station links found; website layout may have changed.')
    return found


def e10_price(soup):
    # Price appears next to the Super E10 label, commonly as 1.77 9 €/l.
    text = soup.get_text(' ', strip=True)
    match = re.search(r'Super\s*E10\s+(?:vor\s+\d+\s+(?:Min\.|Std\.|Stunden|Minuten)\s+)?(\d[,.]\d{2})\s*(\d)?\s*€\s*/\s*l', text, re.I)
    if not match:
        return None
    price = float(match.group(1).replace(',', '.'))
    if match.group(2):
        price += int(match.group(2)) / 1000
    return round(price, 3)


def send(message):
    if not TOKEN or not CHAT:
        raise RuntimeError('Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID first.')
    r = SESSION.post(f'https://api.telegram.org/bot{TOKEN}/sendMessage',
                     json={'chat_id': CHAT, 'text': message, 'disable_web_page_preview': True}, timeout=25)
    r.raise_for_status()
    if not r.json().get('ok'):
        raise RuntimeError('Telegram rejected the message')


def load_state():
    try:
        return json.loads(STATE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def run_once():
    state = load_state()
    listing = stations()
    logging.info('Checking %d ARAL stations', len(listing))
    for url, label in listing.items():
        try:
            soup = get_soup(url)
            price = e10_price(soup)
            if price is None:
                logging.warning('E10 price unavailable: %s', url)
                continue
            below = price < LIMIT
            # Alert on first observation below threshold or after crossing back below.
            if below and not state.get(url, False):
                name = re.sub(r'\s+(?:24h geöffnet|geöffnet|geschlossen)$', '', label)
                message = (f'⛽ ARAL FİYAT ALARMI!\n📍 {name}\n'
                           f'💰 Super E10: {price:.3f} €/L\n'
                           f'🎯 Sınır: {LIMIT:.2f} €/L\n🔗 {url}')
                send(message)
                logging.info('Alert sent: %s, %.3f', name, price)
            state[url] = below
            STATE.write_text(json.dumps(state, indent=2), encoding='utf-8')
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            logging.error('Station failed %s: %s', url, exc)
        time.sleep(1)  # Be gentle to the website.


def main():
    if not TOKEN or not CHAT:
        raise SystemExit('Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID. See file header.')
    while True:
        try:
            run_once()
        except (requests.RequestException, RuntimeError) as exc:
            logging.error('Check failed: %s', exc)
        if os.getenv('RUN_ONCE') == '1':
            break
        time.sleep(INTERVAL)


if __name__ == '__main__':
    main()
