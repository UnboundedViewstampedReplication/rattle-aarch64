# SPDX-License-Identifier: Apache-2.0
"""Build a foldable meetup sheet with Playwright Chromium and ReportLab."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from reportlab.graphics.barcode import qrencoder

ROOT = Path(__file__).resolve().parent


def qr_svg(url):
    qr = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.M)
    qr.addData(url)
    qr.make()
    n = qr.getModuleCount()
    modules = "".join(f"M{x} {y}h1v1h-1Z" for y in range(n) for x in range(n) if qr.isDark(y, x))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -4 {n+8} {n+8}" '
            f'shape-rendering="crispEdges"><path d="{modules}"/></svg>')


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto((ROOT / "handout.html").as_uri())
        page.emulate_media(media="print")
        page.evaluate("document.fonts.ready")
        link = page.locator("#qr")
        link.evaluate("(node,svg)=>node.innerHTML=svg", qr_svg(link.get_attribute("href")))
        boxes = [page.locator(name).bounding_box() for name in (".top", ".fold", ".bottom", "footer")]
        for a,b in zip(boxes, boxes[1:]):
            if a["y"] + a["height"] >= b["y"]:
                raise ValueError(f"Printed regions overlap: {a} and {b}")
        page.pdf(path=ROOT.parent / "web/which-seven.pdf", prefer_css_page_size=True,
                 print_background=True, tagged=True)
        browser.close()


if __name__ == "__main__":
    main()
