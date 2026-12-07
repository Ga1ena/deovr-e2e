"""
Вспомогательный скрипт (не тест): показывает, какие input и элементы шапки есть на странице.
Нужен, чтобы найти реальный селектор поиска. В репозиторий с тестом его можно не включать.

Запуск:  python inspect_page.py            (главная)
         python inspect_page.py https://deovr.com/videos
"""
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "https://deovr.com/"

JS_INPUTS = """els => els.map(e => ({
    type: e.type, placeholder: e.placeholder, name: e.name, id: e.id,
    aria: e.getAttribute('aria-label'), visible: !!(e.offsetWidth || e.offsetHeight)
}))"""

JS_CONTROLS = """els => els.slice(0, 40).map(e => ({
    tag: e.tagName, text: (e.innerText || e.textContent || '').trim().slice(0, 30),
    aria: e.getAttribute('aria-label'), title: e.title, href: e.getAttribute('href'),
    cls: (e.className && e.className.toString().slice(0, 40)) || ''
}))"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=False)
    page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
    page.goto(URL, wait_until="load")
    print("URL:", page.url)

    print("\n=== input ===")
    for item in page.eval_on_selector_all("input", JS_INPUTS):
        print(item)

    print("\n=== элементы шапки (header button / a / [role=button]) ===")
    for item in page.eval_on_selector_all("header button, header a, header [role='button']", JS_CONTROLS):
        print(item)

    print("\n=== всё, где в тексте, aria-label, title или href есть 'search' ===")
    for item in page.eval_on_selector_all(
        "[aria-label*='search' i], [title*='search' i], [href*='search' i], [placeholder*='search' i]",
        JS_CONTROLS,
    ):
        print(item)

    input("\nГотово. Нажмите Enter, чтобы закрыть браузер...")
    browser.close()
