import { chromium } from "playwright";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { Bird } from "lucide-react";
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  for (const size of [192, 512]) {
    await page.setViewportSize({ width: size, height: size });
    await page.setContent(
      "<style>body{display:grid;place-items:center;margin:0;height:100vh;background:#205747;color:white}</style>" +
        renderToStaticMarkup(
          createElement(Bird, { size: size * 0.69, strokeWidth: 1.9 }),
        ),
    );
    await page.screenshot({ path: "public/bird-" + size + ".png" });
  }
} finally {
  await browser.close();
}
