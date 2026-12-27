"""Exercise the production canvas with a deterministic clock, no network or mic."""
from pathlib import Path
import os
import sys
from playwright.sync_api import sync_playwright


def inspect_motion(browser, source):
    js = Path(source).read_text("utf8")
    renderer = js[js.index("    const canvas = $('os-orb');"):]
    renderer = renderer[:renderer.index("    resize();")]
    renderer = renderer.replace("calibrationDial(baseR,", "window.angle = rot; calibrationDial(baseR,")
    page = browser.new_page()
    page.set_content("""<body data-room="command" data-state="idle">
        <div id="orb-stage"><canvas id="os-orb" style="width:820px;height:546px"></canvas>
        <div id="orb-targets"></div><div class="orb-focus-actions"></div></div>""")
    page.on("pageerror", lambda e: print(e, flush=True))
    page.add_script_tag(content="""(() => {
      const $ = id => document.getElementById(id);
      const el = tag => document.createElement(tag);
      const actionButton = () => el('button');
      let renderHeads, activeHeadIdx = 0;
      const requestAnimationFrame = () => {};
    """ + js[js.index("  const HEADS ="):js.index("  const DEPT_COLOR")] +
        js[js.index("  const audioReact ="):js.index("  function selectHead")] +
        renderer + """
        resize();
        window.runTest = () => {
          let now = 100, maxStep = 0;
          frame(now);
          const pixels = ctx.getImageData(260,80,300,300).data;
          let brightness = 0;
          for (let i=0;i<pixels.length;i+=4) {
            brightness += (pixels[i]*.213+pixels[i+1]*.715+pixels[i+2]*.072)*pixels[i+3]/255;
          }
          // Simulate a long-running desktop session and alternating audio levels.
          t = 1830;
          if (typeof rotation !== 'undefined') rotation = 920;
          frame(now+=40);
          for (const state of ['listening','thinking','speaking','idle']) {
            document.body.dataset.state = state;
            for (const level of [.23,0,.1,.5,0,0,.11,0]) {
              const last = window.angle;
              audioReact.level = audioReact.speechLevel = level;
              frame(now+=40);
              const step = window.angle-last;
              if (!Number.isFinite(step)) throw Error('Non-finite rotation');
              maxStep = Math.max(maxStep,Math.abs(step));
            }
          }
          return {maxStep, brightness:brightness/90000};
        };
    })();""")
    result = page.evaluate("runTest()")
    page.close()
    return result


if __name__ == "__main__":
    with sync_playwright() as p:
        chrome = Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe"
        browser = p.chromium.launch(executable_path=str(chrome) if chrome.exists() else None)
        result = inspect_motion(browser, "zeno/ui/os.js")
        print("40 ms frames", result, flush=True)
        assert 0 < result["maxStep"] < .03
        if len(sys.argv) > 1:
            before = inspect_motion(browser, sys.argv[1])
            print("Previous", before, flush=True)
            ratio = result["brightness"] / before["brightness"]
            print("Brightness ratio", ratio)
            assert 1 < ratio < 1.12
        browser.close()
