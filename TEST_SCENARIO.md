# Test scenario: find a video and start playback

**ID:** E2E-01
**Automated by:** `test_deovr_playback.py::test_search_open_video_and_play` (see [README.md](README.md) for how to run it)
**Russian version:** [TEST_SCENARIO.ru.md](TEST_SCENARIO.ru.md)

## User path

Home page -> search -> results -> video page -> start playback in the web player.

- Start: https://deovr.com/
- Example of a video page reached by this path: https://deovr.com/s4997e

## Why I chose this path

It is the main thing a visitor comes to DeoVR for: find a video and watch it. If any link of this chain breaks (search, the results grid, the player, the CDN stream), the product does not deliver its value, and one test touches all of them. It is also a good place to check that a green test means something: the check looks at the real state of the `<video>` element, not at a clicked button.

## Preconditions

- Clean browser profile, **guest** (not signed in), no cookies from earlier visits.
- Desktop viewport 1440 x 900, interface language English.
- Network access to `deovr.com` and to the video CDN (`cdn-vr.deovr.com`).
- A browser that can play the stream. On Windows 10 the bundled Playwright Chromium played an `h265` 2160p file; on other systems a real Chrome may be needed (`--browser-channel chrome`).
- The search query `VR180` returns results, and at least one of them is **not** a premium video (premium videos may have no web player and only a "Play in VR" button).
- No test data to prepare and nothing to clean up afterwards.

## Steps and expected results

| # | Action | Expected result |
|---|---|---|
| 1 | Open https://deovr.com/. | The page loads and its title contains "DeoVR". The search field (`#search-input-control`, placeholder "I'm looking for...") is visible. If a cookie/consent banner appears, it can be closed and no longer covers the page. |
| 2 | Type `VR180` into the search field and press Enter. | The address changes to the search page (`/search?q=VR180`). The results show video cards. |
| 3 | Wait until the results grid stops changing (the page re-renders it after loading), then choose the first card **without** the Premium badge (crown). | At least one non-premium video card is available. The chosen link points to a video page address (6 characters, letters and digits, for example `/79qu73`), not to a service page such as `/videos`. |
| 4 | Click the chosen card. | The browser opens the video page `https://deovr.com/<id>`. |
| 5 | Look at the video page. | The web player block (`data-testid="player-overlay"`) is present and has a start button (`first-play-btn`). Nothing is playing yet. Short preview clips from recommendations do not count as the player. |
| 6 | Click the start button. | The player starts: the control panel with `play-pause-btn` appears, and the main video element exists. It is the full video (for example `.../full_videos_app/h265/..._2160p.mp4`), not a 14-second preview. |
| 7 | Observe the video for a few seconds. | The video is not paused and not ended, it has data for the next frames (`readyState >= 3`) and no error. `currentTime` grows by at least 1 second within 15 seconds. |

**Pass:** all steps give the expected results.
**Fail:** any step does not. The test then prints a snapshot of the page (inputs, controls, `video`/`canvas`/`iframe`, `data-testid` list) or of the `<video>` state to show what went wrong.

## Checks that the test is trustworthy

- Negative control: if the click on the start button is removed from the test, the test fails.
- The log shows which element was verified (the full film, about 76 minutes long), so a preview clip cannot pass for the main video.
- Demo mode (`DEOVR_WATCH_SEC=10`) keeps the window open while the timeline moves, so playback can be seen with the eyes.

## Out of scope

- The "Play in VR" button (sends the video to a headset, needs an account and a device).
- Premium videos, signed-in users, mobile browsers and the DeoVR apps.
- Pause, seek, quality switching, volume and the "Next Video" button.
- Other browsers than Chromium/Chrome.

## Assumptions and risks

- The markup details (`#search-input-control`, `data-testid` values, video address format) were checked in DevTools and may change with a new site build. Hashed CSS classes are not used.
- The set of search results changes over time, so the test picks the first suitable card, not a fixed video.
- The player draws into a `<canvas>` and creates the `<video>` in code, without attaching it to the page. The test therefore remembers the elements that `play()` was called on. If the site changes this approach, the test will report that no main video was found.
