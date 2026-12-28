# SPDX-License-Identifier: Apache-2.0
"""Render the existing illustrations and titles as link previews with Playwright."""
from pathlib import Path
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[1] / "web"
LAYOUT = """
body { width: 1200px; height: 630px; margin: 0; display: grid; padding: 62px 68px;
       grid-template-columns: 1fr 1fr; column-gap: 24px; align-items: center }
.brand { position:absolute; top:58px; left:68px; font-size: 32px }
.brand img { width: 54px; height: 54px }
h1 { font-size: 98px; line-height: .96; letter-spacing: -.055em; text-align:left; margin-left: -.05em }
p { font: 520 30px/1.1 var(--display); margin: 32px 0 0; letter-spacing: -.02em; color: var(--grey) }
article { transform: translateY(36px); margin: 0 }
body.proof { grid-template-columns: 416px 1fr }
body.proof h1 { font-size: 89px }
#tiles { width: 100%; margin-top:60px }
.score { text-align:center; background:var(--blue); border-radius: 22px; padding: 90px 0; font-size: 210px }
.pair { text-align:center; gap:24px; margin: 52px 0 0; font-size:28px }
.token { font-size: 176px }
"""


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1200, "height": 630})
        for name, selector, caption in [
            ("meetup", ".pair", "A three-minute ARM64 experiment"),
            ("scorekeeper", ".score", "Rebuild a program on your Mac"),
            ("proof", "#tiles", "One ARM64 Linux proof"),
        ]:
            page.goto((WEB / f"{name}.html").as_uri())
            page.add_style_tag(content=LAYOUT)
            page.evaluate("""([name,selector,caption]) => {
                const get = s => document.querySelector(s);
                const article = document.createElement('article');
                const text = document.createElement('p');
                text.textContent = caption;
                const heading = get('h1');
                if (name === 'proof') heading.textContent = "Why exit with 21?";
                article.append(heading,text);
                document.body.className = name;
                document.body.replaceChildren(get('.brand'),article,get(selector));
                return document.fonts.ready;
            }""", [name, selector, caption])
            page.screenshot(path=WEB / f"{name}.png")
        browser.close()


if __name__ == "__main__":
    main()
