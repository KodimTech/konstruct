# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.64.1"]
# ///
"""Runs the browser checks of a konstruct run, each criterion in its own recorded session.

    uv run qa_runner.py <checks.py> <out-dir> <base-url> <AC…>

Headless: nothing opens on screen. Leaves <AC>.webm, <AC>.png and results.json. The QA agent
writes only checks.py, so it cannot change how a check is judged. From shipit's qa template.
"""
import contextlib
import importlib.util
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, sync_playwright
from playwright.sync_api import expect as playwright_expect

SIZE = {"width": 1280, "height": 720}
HOLD = 1200  # ms the video rests on each step, so a person can follow it
asserted = 0


def expect(*args, **kwargs):
    global asserted
    asserted += 1
    return playwright_expect(*args, **kwargs)


def show(locator):
    """Bring the element to the middle of the video, outline it, and rest there."""
    locator.evaluate("""(el, ms) => {
        el.scrollIntoView({block: 'center', inline: 'center', behavior: 'smooth'});
        el.animate({outline: ['4px solid #e11d48', '4px solid #e11d48'], outlineOffset: ['3px', '3px']}, ms);
    }""", HOLD)  # an animation, so the page's own styles come back untouched
    locator.page.wait_for_timeout(HOLD)


def shown(action):
    def wrapped(self, *args, **kwargs):
        show(self)
        return action(self, *args, **kwargs)
    return wrapped


for name in ("click", "dblclick", "fill", "press", "press_sequentially", "check", "uncheck", "set_checked", "select_option", "hover"):
    setattr(Locator, name, shown(getattr(Locator, name)))


def shrink(video, browser):
    """Same size and frame rate, a fraction of the bytes: the evidence stays with the run's history."""
    ffmpeg = sorted(f for parent in Path(browser).parents for f in parent.glob("ffmpeg-*/ffmpeg*"))  # Playwright's own
    small = video.with_suffix(".tmp")
    done = ffmpeg and subprocess.run([ffmpeg[-1], "-y", "-v", "error", "-i", video, "-c:v", "libvpx-vp9", "-crf", "30",
                                      "-b:v", "0", "-row-mt", "1", "-cpu-used", "4", "-f", "webm", small]).returncode == 0
    if done and small.stat().st_size < video.stat().st_size:
        small.replace(video)
    small.unlink(missing_ok=True)


def main(path, out, base_url, ids):
    global asserted
    sys.modules["qa"] = sys.modules[__name__]  # checks.py says `from qa import expect, show`
    spec = importlib.util.spec_from_file_location("checks", path)
    checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checks)
    results, raw = [], out / "raw"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(slow_mo=300)  # slowed so a person can follow the video
        for name in ids:
            check, why, asserted, began = getattr(checks, name), None, 0, time.monotonic()
            context = browser.new_context(base_url=base_url, viewport=SIZE, record_video_dir=raw, record_video_size=SIZE)
            page = context.new_page()
            try:
                check(page)
                why = None if asserted else "the check proves nothing: it never calls expect()"
            except (AssertionError, PlaywrightError) as e:  # one line with the call log, which names the locator
                why = " ".join((str(e).split("Aria snapshot:")[0] or type(e).__name__).split())[:800]
            except Exception as e:
                why = f"the check itself is broken: {type(e).__name__}: {e}"[:800]
            url = page.url
            with contextlib.suppress(PlaywrightError):  # the page may have crashed or closed itself
                page.wait_for_timeout(2 * HOLD)  # the final state stays on the last frames
                page.screenshot(path=out / f"{name}.png")
            context.close()
            Path(page.video.path()).replace(out / f"{name}.webm")
            shrink(out / f"{name}.webm", playwright.chromium.executable_path)
            results.append({"id": name, "criterion": (check.__doc__ or "").strip(), "ok": why is None, "why": why, "url": url,
                            "seconds": round(time.monotonic() - began), "video": f"{name}.webm",
                            "screenshot": f"{name}.png" if (out / f"{name}.png").is_file() else None})
        browser.close()
    shutil.rmtree(raw, ignore_errors=True)  # videos of extra tabs
    (out / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4:])
