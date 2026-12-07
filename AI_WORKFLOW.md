# AI workflow note

## Tools

- **Gemini** was used once, to design the prompt for the main task.
- **Claude** (chat) wrote and iterated on the test, the README and a small helper for inspecting the page.
- I ran every version of the test myself on the live site (Windows 10, PyCharm, Playwright with Chromium) and checked every locator in Chrome DevTools. The AI could only read pages as static text, so it could not run or verify the test. It was my DevTools that decided what was true.

## Key prompts

1. **Prompt for the prompt (Gemini).** I asked what I should tell Claude to get a working E2E test for deovr.com with pytest + Playwright. Gemini suggested four ingredients:
   - context and stack: Python, pytest, Playwright sync API, the flow search, open video, start playback;
   - an anti-hallucination barrier: do not invent selectors, `data-testid` or routes; use fallbacks and mark what must be checked in the browser;
   - resilience: explicit waits, no `time.sleep`, check the real `<video>` state, clear failure messages;
   - no over-engineering: one test and a few helpers.
2. **Main prompt (Claude).** I gave it the role "Senior FullStack QA Automation Engineer" and the scenario: open the home page, find a video through search, open it from the results, start playback and assert that playback is really active. I added the constraints above and asked for the test file, `requirements.txt`, a short README and a list of likely flaky points.
3. **Follow-up prompts.** After each failed run I pasted the full traceback, console output, DOM screenshots or real links from the site, and asked for a targeted fix. Each AI mistake went back into the chat as data.

## What the AI did well

- Produced a clean first structure: one test, small helpers, explicit waits (`expect`, `wait_for_function`), no `sleep`.
- Proposed the right assertion: the state of the `<video>` element (not paused, `readyState >= 3`, `currentTime` growing) instead of "the Play button was clicked".
- Marked every guessed selector with a "verify in DevTools" comment (I removed these markers from the final code once each selector was confirmed), and made failures print a snapshot of the page (inputs, controls, `video`/`canvas`/`iframe`, `data-testid` list). Because of this, each failed run gave me useful data instead of a vague timeout.
- Quickly wrote DevTools console snippets and a small inspection script (kept out of the repo) that I ran to collect page facts.

## What I had to fix or verify myself

| Problem | How it showed up | Fix |
|---|---|---|
| Virtual environment copied from another project | `Fatal error in launcher` on `pip` | I recreated `.venv` |
| Search field not found | The AI's fallback locators (role `searchbox`, placeholder "search") matched nothing | I inspected the DOM: `input#search-input-control`, placeholder "I'm looking for...", no `aria-label`. The AI's inspection script also crashed on SVG elements and was fixed |
| Video link pattern too narrow | The AI generalized from one example (`/s4997e`, digit required) | I supplied more links: IDs are 6 characters `[a-z0-9]`, no prefix, may have no digits. `/videos` and `/photos` also have 6 letters, so an explicit deny-list was added |
| Click on a result card timed out | The results grid re-renders after load and the chosen link is detached | Wait until the set of links stops changing, then re-pick the link if the click fails |
| Wrong `<video>` checked | The first `<video>` on the page was a 14-second hover preview (`/preview/` in its `src`) | Previews are excluded, the search is scoped to the player container |
| Wrong diagnosis of the player | The AI first assumed the page was premium ("Play in VR" only). My console checks showed `videos: 0`, `canvases: 1` and `data-testid`: `first-play-btn` before `play-pause-btn` | Start with `first-play-btn`; capture the `<video>` that is created in code and never attached to the DOM by hooking `HTMLMediaElement.prototype.play` with `add_init_script` |
| Premium detection flaw | My console table showed two links per card with the same `href`, and only the first was marked premium | A video is premium if any of its links is marked |
| Signed CDN links in logs | The log printed `Signature` and `AWSAccessKeyId` | The logged `src` has no query string |

## How I validated the result

- The log shows which element was verified: the full film (`.../full_videos_app/h265/..._2160p.mp4`, duration about 76 minutes), not a preview.
- Negative control: when I remove the Play click, the test fails.
- A demo mode (`DEOVR_WATCH_SEC`) keeps the window open while the timeline moves, so I could see the playback with my own eyes.
- Stability: I ran the test 7 times in a row and all 7 runs passed.

## Takeaways

The "do not invent selectors" rule helped a lot: nothing was presented as fact, so every guess was easy to find and check. Still, the AI guessed wrong several times (search field, link pattern, which `<video>`, the player structure). It took five failing test runs and two tooling errors before the first green run, and then 7 green runs in a row. Each loop was the same: run, paste the traceback or DOM, get a targeted fix. The AI is fast at writing and restructuring code; I was needed for facts about the live site and for deciding when a green test is trustworthy.

A Russian version of this note is in [AI_WORKFLOW.ru.md](AI_WORKFLOW.ru.md).
