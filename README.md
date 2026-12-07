# DeoVR E2E: search -> video page -> playback

A single end-to-end test in Python 3 with pytest and Playwright (sync API).

**Scenario:** open https://deovr.com/ -> find a video through search -> open the video page from the results -> start playback in the web player and check, by the state of the `<video>` element, that it is really playing (not paused, there is data for the next frames, `currentTime` grows).

The test scenario (preconditions, steps, expected results) is in [TEST_SCENARIO.md](TEST_SCENARIO.md). How I worked with AI while building this test (prompts, what I had to fix by hand): see [AI_WORKFLOW.md](AI_WORKFLOW.md). A Russian version of this README is in [README.ru.md](README.ru.md).

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
playwright install chrome        # optional: run in a real Chrome
```

## Run

```bash
# Basic run (bundled Chromium, headless)
pytest

# With a window and a log of what was actually verified
pytest --headed --log-cli-level=INFO

# Real Chrome + artifacts for debugging failures (screenshot, video, trace)
pytest --browser-channel chrome --headed \
  --screenshot only-on-failure --video retain-on-failure --tracing retain-on-failure

# Open a trace
playwright show-trace test-results/<test-folder>/trace.zip
```

Environment variables (optional):

| Variable | Default | Purpose |
|---|---|---|
| `DEOVR_URL` | `https://deovr.com/` | address of the environment under test |
| `DEOVR_QUERY` | `VR180` | a search query that should return results |
| `DEOVR_WATCH_SEC` | `0` | demo mode: keep watching playback for N more seconds of video after the check |

## How to see the playback with your own eyes

```bash
# Windows PowerShell: 10 seconds of video, slowed-down actions, video recording and a screenshot
$env:DEOVR_WATCH_SEC = "10"
pytest --headed --slowmo 300 --video on --screenshot on --log-cli-level=INFO
```

The window stays open until the timeline advances 10 more seconds of video. The recording (`video.webm`) and the screenshot are saved in `test-results/`. The video plays with sound.

## What I found out about the site and how the test reflects it

Everything below was checked in DevTools on the live site. The selectors rely on stable attributes, not on hashed CSS classes (`_container_1l53s_9` can change with any build).

| Finding | Solution in the test |
|---|---|
| Search field: `<input id="search-input-control" placeholder="I'm looking for...">`, no `aria-label` and no `searchbox` role | Locator `#search-input-control`; fallbacks: placeholder and role |
| Search changes the address to `/search?q=...` | The test checks that the URL changed after Enter |
| Video ID: exactly 6 characters `[a-z0-9]` with no prefix (`/s4997e`, `/kp6s24`); service pages `/videos` and `/photos` also have 6 letters | A regex with an explicit deny-list |
| The results grid is re-rendered after loading (SSR + hydration), and a picked link can disappear | Wait until the list of links settles, and re-pick the card if a click fails |
| Every card has two links with the same `href` (thumbnail and title), and the Premium badge is visible only from the first | A video is premium if at least one of its links is flagged |
| The video page contains preview clips from recommendations (`<video class="_videoPreview_...">`, `src` contains `/preview/`) | Previews are excluded when looking for the main `<video>` |
| The player draws into a `<canvas>` and there is no `<video>` in the DOM (`videos: 0, canvases: 1`) | `add_init_script` remembers the elements `play()` was called on, even if detached from the DOM |
| Before the first start the player has only `first-play-btn`; `play-pause-btn` appears after it | The test looks for `first-play-btn` first, then `play-pause-btn` |
| The "Play in VR" button sends the video to a headset (Remote Launch); it is not browser playback | The test uses the web player buttons, not "Play in VR" |

## How the test checks that the video is playing

A button click is not enough. After the start, the test waits with `wait_for_function` for:

1. `!video.paused && !video.ended && video.readyState >= 3 && !video.error`;
2. `video.currentTime` to move forward by at least 1 second.

On failure, the message contains a snapshot of the state (`paused`, `readyState`, `networkState`, `currentTime`, `error`, `src`), and on success the log shows which element was verified. There are no hard `sleep` calls in the test.

## Sources of flakiness and how to check them

| Risk | What to check |
|---|---|
| **Cookie/consent banners and an age gate** cover the page | Open the site in a clean profile. If a banner appears, find its container and button text and update `OVERLAY_SCOPE` and `OVERLAY_BUTTON_RE`. Add an age gate as a separate explicit step. |
| **Feed and results load lazily and are re-rendered** | Reload the page on a slow network (DevTools -> Network -> Slow 4G). The test waits until the list of links stops changing. |
| **Markup changes.** Hashed classes change with every build | The test uses `id` and `data-testid`. If it fails, re-check them in Elements. |
| **A different player structure.** If the site moves to WebCodecs or puts the player into an iframe | Console: `document.querySelectorAll('video').length`, `canvas`, and check whether the player is inside an `<iframe>`. The test expects the player in the main document and does not support iframes. The error message shows the `tracked` list (elements `play()` was called on). |
| **Premium videos.** They may have no web player | The test skips cards with the Premium badge. Re-check the badge on the results page if the choice starts landing on premium videos. |
| **Codecs and GPU.** HEVC/H.264 support depends on the OS and the browser build; WebGL may be unavailable in headless mode | On Windows 10 the bundled Chromium played `h265` 2160p. On Linux or in CI the result may differ. If `error.code == 4`, run with `--browser-channel chrome` and `--headed`. |
| **Autoplay and gestures.** Clicking an already playing video pauses it | The test presses `play-pause-btn` only if the video is not playing. |
| **Bot protection (Cloudflare) in headless mode** | If a challenge appears, run with `--headed` and a real Chrome. Do not bypass the protection; agree on a test environment instead. |
| **Large videos (8K).** Buffering depends on the network | Increase `PLAY_TIMEOUT_MS`. Do not add `sleep`. |
| **Dependence on search content.** The query `VR180` may stop returning results | Set another `DEOVR_QUERY`. |

## Known limitations

- `currentTime` growing proves that the media element is playing; it does not prove that the picture is drawn on the canvas (a WebGL rendering failure would not be caught).
- The test runs as a **guest**: the site may behave differently for signed-in users and in other regions.
- The test verifies playback in the web player. The "Play in VR" button (sending to a headset) needs an account and a device and is out of scope.
- With pytest 9.1 and newer, a yellow `PytestRemovedIn10Warning` about the `base_url` fixture appears at the end of the run ("Session-scoped fixtures defined as instance methods are deprecated"). It comes from the Playwright pytest plugin (or one of its dependencies), not from this project: the project defines no `base_url` fixture and no test classes. It does not affect the result of the test; pytest only announces that this pattern will stop working in pytest 10, so the plugin has to be fixed upstream.

## A note on logs

Video addresses on the CDN are signed (the query parameters `Signature`, `AWSAccessKeyId` and `Expires`). The test logs `src` without the query string, but screenshots, traces and HAR files may contain full links. Do not publish them in a public repository.
