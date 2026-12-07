"""E2E: DeoVR - search for a video, open it, start playback and verify it is really playing."""
import logging
import os
import re
from urllib.parse import urlparse

import pytest
from playwright.sync_api import ElementHandle, Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeout

log = logging.getLogger(__name__)

# --- Settings (environment variables override the defaults) ----------------------------
BASE_URL = os.getenv("DEOVR_URL", "https://deovr.com/")
SEARCH_QUERY = os.getenv("DEOVR_QUERY", "VR180")
WATCH_SEC = float(os.getenv("DEOVR_WATCH_SEC", "0"))  # demo mode: keep watching N more seconds

PLAY_TIMEOUT_MS = 30_000      # an 8K stream needs time to buffer
ADVANCE_TIMEOUT_MS = 15_000
MIN_PROGRESS_SEC = 1.0

# The host comes from BASE_URL, so DEOVR_URL (e.g. a staging site) works with the link patterns too.
_HOST = re.escape((urlparse(BASE_URL).hostname or "deovr.com").removeprefix("www."))

# A video ID is exactly 6 characters [a-z0-9] with no prefix and not necessarily a digit
# (/s4997e, /kp6s24, /aqsxnw). Service pages /videos and /photos also have 6 letters, so they
# are excluded explicitly. Add other 6-letter routes here if they appear.
_NOT_VIDEO = "videos|photos|search|signin|signup|upload|logout"
VIDEO_ID = rf"(?!(?:{_NOT_VIDEO})(?:[/?#]|$))[a-z0-9]{{6}}"
VIDEO_PATH_RE = re.compile(
    rf"^(?:https?://(?:www\.)?{_HOST}(?::\d+)?)?/{VIDEO_ID}/?(?:[?#].*)?$", re.I
)
VIDEO_URL_RE = re.compile(
    rf"^https?://(?:www\.)?{_HOST}(?::\d+)?/{VIDEO_ID}/?(?:[?#].*)?$", re.I
)

# Buttons are searched only inside dialogs/banners so that no ordinary button is clicked by
# accident. An age gate, if it appears, needs its own explicit step.
OVERLAY_SCOPE = (
    '[role="dialog"], [role="alertdialog"], '
    '[id*="cookie" i], [class*="cookie" i], [id*="consent" i], [class*="consent" i]'
)
OVERLAY_BUTTON_RE = re.compile(r"^(accept( all)?|i agree|agree|got it|allow all)$", re.I)

# Playing = not paused, not ended, data for the next frames, no error.
JS_IS_PLAYING = "v => !v.paused && !v.ended && v.readyState >= 3 && !v.error"

# The player draws into a <canvas> and there may be no <video> in the DOM (videos: 0,
# canvases: 1). So the main <video> is looked up among <video> elements inside the player and
# among elements remembered by JS_TRACK_MEDIA. Hover previews (/preview/ in src) are skipped.
JS_MAIN_VIDEO = """() => {
    const isPreview = v => /\\/preview\\//i.test(v.currentSrc || v.src || '') || /preview/i.test(String(v.className));
    const area = v => { const r = v.getBoundingClientRect(); return r.width * r.height; };
    const overlay = document.querySelector('[data-testid="player-overlay"]');
    const scope = overlay && overlay.parentElement ? overlay.parentElement : document;
    const inDom = [...scope.querySelectorAll('video')];
    const tracked = (window.__deovrMedia || []).filter(m => m.tagName === 'VIDEO');
    const vids = [...new Set([...inDom, ...tracked])].filter(v => !isPreview(v));
    vids.sort((a, b) => area(b) - area(a));
    return vids[0] || null;
}"""

# Remembers elements play() is called on, even if they are never attached to the DOM.
# Installed with page.add_init_script before the first navigation.
JS_TRACK_MEDIA = """(() => {
    if (window.__deovrMediaHooked) return;
    window.__deovrMediaHooked = true;
    window.__deovrMedia = [];
    const originalPlay = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function (...args) {
        if (!window.__deovrMedia.includes(this)) window.__deovrMedia.push(this);
        return originalPlay.apply(this, args);
    };
})();"""

# Web player test ids. Before the first start only first-play-btn exists; play-pause-btn
# appears after it. Premium videos have no web player (only "Play in VR"), so they are skipped.
PLAYER_OVERLAY_ID = "player-overlay"
PLAY_BUTTON_ID = "play-pause-btn"
FIRST_PLAY_ID = "first-play-btn"

# Video cards with a premium flag. Card = closest ancestor of the video link that also holds a
# channel link; premium = the card holds a link with "premium" in its href (the crown badge).
# Every card yields two links to the same video, and only the first one gets premium=true.
JS_VIDEO_CARDS = """pattern => {
    const re = new RegExp(pattern, 'i');
    const out = [];
    for (const a of document.querySelectorAll('a[href]')) {
        const href = a.getAttribute('href');
        if (!re.test(href)) continue;
        let card = a, found = false;
        for (let i = 0; i < 6 && card.parentElement; i++) {
            card = card.parentElement;
            if (card.querySelector('a[href*="/channel/"]')) { found = true; break; }
        }
        out.push({href, premium: found && !!card.querySelector('a[href*="premium"]')});
    }
    return out;
}"""


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {
        **browser_context_args,
        "viewport": {"width": 1440, "height": 900},
        "locale": "en-US",
    }


# --- Helpers ---------------------------------------------------------------------------
def dismiss_overlays(page: Page) -> None:
    """Close cookie/consent banners if present. A failing click is a real error, not ignored."""
    buttons = page.locator(OVERLAY_SCOPE).get_by_role("button", name=OVERLAY_BUTTON_RE)
    for _ in range(3):
        visible = [b for b in buttons.all() if b.is_visible()]
        if not visible:
            return
        log.info("Closing a banner with the button: %r", visible[0].inner_text())
        visible[0].click(timeout=5_000)
        expect(visible[0]).to_be_hidden(timeout=5_000)


def search_for(page: Page, query: str) -> None:
    # The field is <input id="search-input-control" placeholder="I'm looking for...">, with no
    # aria-label and no searchbox role, so the id is the main locator.
    search_box = (
        page.locator("#search-input-control")
        .or_(page.get_by_placeholder(re.compile(r"looking for|search", re.I)))
        .or_(page.get_by_role("searchbox"))
        .first
    )
    if not search_box.is_visible():
        # On narrow screens the field may expand from a magnifier button.
        opener = (
            page.get_by_role("button", name=re.compile("search", re.I))
            .or_(page.get_by_role("link", name=re.compile("search", re.I)))
        )
        if opener.count() == 0:  # fail fast instead of waiting 30 s
            inputs = page.eval_on_selector_all(
                "input",
                "els => els.map(e => ({type: e.type, placeholder: e.placeholder, "
                "id: e.id, aria: e.getAttribute('aria-label')}))",
            )
            controls = page.eval_on_selector_all(
                "header button, header a, header [role='button']",
                "els => els.slice(0, 20).map(e => ({tag: e.tagName, "
                "text: (e.innerText || e.textContent || '').trim().slice(0, 30), "
                "aria: e.getAttribute('aria-label'), title: e.title, "
                "href: e.getAttribute('href')}))",
            )
            raise AssertionError(
                f"Search field or search button not found on {page.url}. It may be an icon "
                f"without an accessible name, or search may be on another page. "
                f"Inputs found: {inputs}. Header elements: {controls}. "
                f"Find the real selector with `playwright codegen` and fix search_for."
            )
        opener.first.click()
    expect(search_box).to_be_visible(timeout=10_000)
    search_box.fill(query)
    search_box.press("Enter")
    expect(page).to_have_url(re.compile(r"/search\b"), timeout=15_000)  # search opens /search?q=...


def pick_video_href(page: Page) -> str:
    """Return the href of the first non-premium video card in the search results."""
    # Cards load lazily. The selector is broad on purpose: VIDEO_PATH_RE does the selection.
    js_has_video_link = (
        "pattern => [...document.querySelectorAll('a[href]')]"
        ".some(a => new RegExp(pattern, 'i').test(a.getAttribute('href')))"
    )
    try:
        page.wait_for_function(js_has_video_link, arg=VIDEO_PATH_RE.pattern, timeout=15_000)
    except PlaywrightTimeout:
        sample = page.eval_on_selector_all(
            "a[href]", "els => els.slice(0, 15).map(e => e.getAttribute('href'))"
        )
        raise AssertionError(
            f"No video links matching the pattern {VIDEO_PATH_RE.pattern} appeared on the "
            f"page within 15 s. Example hrefs on the page: {sample}. "
            f"Check the pattern and the query {SEARCH_QUERY!r} in DevTools."
        ) from None

    cards = page.evaluate(JS_VIDEO_CARDS, VIDEO_PATH_RE.pattern)
    # The badge is visible from one of two links per card, so a video is premium if ANY of its
    # links is flagged.
    premium_hrefs = {c["href"] for c in cards if c["premium"]}
    free = [c for c in cards if c["href"] not in premium_hrefs]
    if not free:
        log.warning("All cards found are flagged as premium or the flag is undefined; "
                    "taking the first one. Check JS_VIDEO_CARDS in DevTools.")
    chosen = free or cards
    # Prefer plain hrefs over /id#comments-section (stable sort keeps the page order).
    chosen.sort(key=lambda c: bool(re.search(r"[?#]", c["href"])))
    return chosen[0]["href"]


def wait_results_settled(page: Page, quiet_ms: int = 1_000, timeout_ms: int = 20_000) -> None:
    """Wait until the set of video links stops changing.

    The results page is re-rendered after loading (SSR + hydration), so a link picked too early
    can disappear from the DOM. This is a condition checked on every frame, not a sleep.
    """
    js_settled = """([pattern, quietMs]) => {
        const re = new RegExp(pattern, 'i');
        const now = [...document.querySelectorAll('a[href]')]
            .map(a => a.getAttribute('href')).filter(h => re.test(h)).join('|');
        const s = (window.__deovrSettle = window.__deovrSettle || {last: null, since: 0});
        if (now !== s.last) { s.last = now; s.since = performance.now(); return false; }
        return now !== '' && performance.now() - s.since >= quietMs;
    }"""
    page.evaluate("window.__deovrSettle = undefined")
    try:
        page.wait_for_function(js_settled, arg=[VIDEO_PATH_RE.pattern, quiet_ms], timeout=timeout_ms)
    except PlaywrightTimeout:
        raise AssertionError(
            f"The video list on {page.url} did not settle within {timeout_ms} ms: the links keep "
            f"changing. Open the page in a browser and check whether the grid flickers."
        ) from None


def open_first_video(page: Page, attempts: int = 3) -> None:
    """Click the first video card; if it vanished because of a re-render, pick a link again."""
    last_error = None
    for attempt in range(1, attempts + 1):
        wait_results_settled(page)
        href = pick_video_href(page)
        log.info("Attempt %d/%d, opening the video: %s", attempt, attempts, href)
        try:
            page.locator(f"a[href='{href}']").first.click(timeout=5_000)
            return
        except PlaywrightTimeout as error:
            last_error = error
            log.warning("Click on %s failed: %s", href, str(error).splitlines()[0])
    raise AssertionError(
        f"Could not click the video card in {attempts} attempts. The results grid is being "
        f"re-rendered or the card is covered. Last error: {last_error}"
    ) from last_error


def find_main_video(page: Page, timeout_ms: int) -> ElementHandle | None:
    """Return the main <video> or None. The video page also holds paused hover previews, so
    "the first <video>" is wrong; the main one may appear only after the start button."""
    try:
        handle = page.wait_for_function(JS_MAIN_VIDEO, timeout=timeout_ms)
    except PlaywrightTimeout:
        return None
    return handle.as_element()


def describe_player(page: Page) -> dict:
    """Snapshot of the page around the player, for error messages."""
    return page.evaluate(
        """() => ({
            videos: [...document.querySelectorAll('video')].map(v => ({
                cls: String(v.className).slice(0, 40), src: (v.currentSrc || v.src || '').split('?')[0].slice(-60),
                paused: v.paused, w: Math.round(v.getBoundingClientRect().width),
                h: Math.round(v.getBoundingClientRect().height)})),
            url: location.href,
            testids: [...document.querySelectorAll('[data-testid]')].map(e => e.dataset.testid),
            overlay: (() => { const o = document.querySelector('[data-testid="player-overlay"]');
                return o ? Object.assign({}, o.dataset) : null; })(),
            thumbnailVisible: (() => { const t = document.querySelector('[class*="thumbnailWrapper"]');
                return t ? t.dataset.visible : null; })(),
            tracked: (window.__deovrMedia || []).map(m => ({tag: m.tagName, paused: m.paused,
                src: (m.currentSrc || m.src || '').split('?')[0].slice(-60), inDom: document.contains(m)})),
            canvases: document.querySelectorAll('canvas').length,
            iframes: [...document.querySelectorAll('iframe')].map(f => (f.src || f.id || '').slice(0, 80)),
            controls: [...document.querySelectorAll('button, [role=button], a')]
                .filter(e => /play|watch|vr/i.test((e.getAttribute('aria-label') || '') + ' ' +
                    (e.title || '') + ' ' + (e.innerText || e.textContent || '').slice(0, 40)))
                .slice(0, 15).map(e => ({tag: e.tagName,
                    text: (e.innerText || e.textContent || '').trim().slice(0, 30),
                    aria: e.getAttribute('aria-label'), title: e.title}))
        })"""
    )


def video_state(handle: ElementHandle) -> dict:
    # src without the query string: CDN links are signed (Signature, AWSAccessKeyId).
    return handle.evaluate(
        """v => ({
            paused: v.paused, ended: v.ended, readyState: v.readyState,
            networkState: v.networkState, currentTime: v.currentTime,
            duration: v.duration, muted: v.muted, src: (v.currentSrc || '').split('?')[0] || null,
            error: v.error ? {code: v.error.code, message: v.error.message} : null
        })"""
    )


def wait_condition(page: Page, handle: ElementHandle, expression: str, arg, timeout_ms: int) -> bool:
    """True if the condition became true in time. A timeout here is expected, not an error."""
    try:
        # Not handle.owner_frame(): it may return None for an element detached from the DOM.
        page.wait_for_function(expression, arg=arg, timeout=timeout_ms)
        return True
    except PlaywrightTimeout:
        return False


def start_playback(page: Page) -> ElementHandle:
    """Start playback like a user would and return the main <video>."""
    overlay = page.get_by_test_id(PLAYER_OVERLAY_ID)
    first_play = page.get_by_test_id(FIRST_PLAY_ID).first
    play_pause = page.get_by_test_id(PLAY_BUTTON_ID).first
    try:
        overlay.wait_for(state="attached", timeout=15_000)
        first_play.or_(play_pause).first.wait_for(state="attached", timeout=15_000)
    except PlaywrightTimeout:
        only_play_in_vr = page.get_by_role("button", name=re.compile(r"play in vr", re.I)).count()
        hint = (" The page has a 'Play in VR' button (send to a headset) but no web player."
                if only_play_in_vr else "")
        raise AssertionError(
            f"On {page.url} there is no player block [data-testid={PLAYER_OVERLAY_ID}] or "
            f"start button ({FIRST_PLAY_ID} / {PLAY_BUTTON_ID}).{hint} "
            f"What is on the page: {describe_player(page)}"
        ) from None

    if first_play.count():
        first_play.click(timeout=10_000)
    else:
        # Click only if the video is really paused: a video that autoplays but is still
        # buffering is not paused, and a click would pause it. assert_playing verifies the rest.
        handle = find_main_video(page, timeout_ms=3_000)
        if handle and not handle.evaluate("v => v.paused"):
            log.info("Playback has already started.")
            return handle
        play_pause.click(timeout=10_000)

    # The <video> is created after the start, so look for it again.
    handle = find_main_video(page, timeout_ms=20_000)
    assert handle is not None, (
        f"No main <video> found within 20 s after the start: neither in the player DOM nor "
        f"among the elements play() was called on. The player may not use <video> at all "
        f"(e.g. WebCodecs). What is on the page: {describe_player(page)}"
    )
    return handle


def assert_playing(page: Page, handle: ElementHandle) -> None:
    """The video is playing: not paused, enough data, no error, and currentTime moves forward."""
    if not wait_condition(page, handle, JS_IS_PLAYING, handle, PLAY_TIMEOUT_MS):
        state = video_state(handle)
        hint = ""
        if state["error"] and state["error"]["code"] == 4:
            hint = (" Code 4 (SRC_NOT_SUPPORTED): the browser probably lacks the required codec. "
                    "Run with --browser-channel chrome.")
        raise AssertionError(
            f"The video did not start playing within {PLAY_TIMEOUT_MS} ms "
            f"(expected: not paused, readyState >= 3, no error). State: {state}.{hint}"
        )

    start_time = handle.evaluate("v => v.currentTime")
    progressed = wait_condition(
        page,
        handle,
        "([v, t0]) => !v.paused && v.currentTime >= t0 + " + str(MIN_PROGRESS_SEC),
        [handle, start_time],
        ADVANCE_TIMEOUT_MS,
    )
    assert progressed, (
        f"currentTime did not advance by at least {MIN_PROGRESS_SEC} s within {ADVANCE_TIMEOUT_MS} ms "
        f"(start: {start_time}). The video is stuck or keeps buffering. "
        f"State: {video_state(handle)}"
    )
    # The log shows which element was verified (full video, not a preview).
    log.info("Playback confirmed. Start currentTime=%.2f, state: %s",
             start_time, video_state(handle))


def watch_playback(page: Page, handle: ElementHandle, seconds: float) -> None:
    """Demo: wait until the timeline advances `seconds` more seconds of video time."""
    start = handle.evaluate("v => v.currentTime")
    log.info("Demo mode: watching playback for %s more s (currentTime=%.1f)", seconds, start)
    ok = wait_condition(
        page, handle,
        "([v, t0, n]) => !v.paused && v.currentTime >= t0 + n",
        [handle, start, seconds],
        int((seconds + 15) * 1000),
    )
    assert ok, f"The video stopped during the demo. State: {video_state(handle)}"


# --- Test ------------------------------------------------------------------------------
def test_search_open_video_and_play(page: Page) -> None:
    page.add_init_script(JS_TRACK_MEDIA)

    # 1. Home page
    page.goto(BASE_URL, wait_until="domcontentloaded")
    expect(page).to_have_title(re.compile("DeoVR", re.I))
    dismiss_overlays(page)

    # 2. Search
    search_for(page, SEARCH_QUERY)
    dismiss_overlays(page)

    # 3. Open the first video from the results
    open_first_video(page)
    page.wait_for_url(VIDEO_URL_RE, timeout=15_000)
    dismiss_overlays(page)

    # 4. Start playback and verify that the main player is really playing
    handle = start_playback(page)
    assert_playing(page, handle)
    if WATCH_SEC > 0:
        watch_playback(page, handle, WATCH_SEC)
