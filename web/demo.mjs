import { chromium } from "playwright";
import { mkdirSync } from "node:fs";
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 720, height: 840 } });
mkdirSync("../server/demo", { recursive: true });
const examples = [
  [
    "salad",
    "Салат без майонеза",
    "Состав — кукуруза, яйцо, йогурт",
    "Кукуруза 150 г · Яйцо 1 шт. · Йогурт 2 ст. л.",
    "Нарежьте яйцо. Перемешайте с кукурузой и йогуртом.",
    "15 минут",
    "#ffdd75",
  ],
  [
    "beans",
    "Салат с фасолью",
    "Вместо майонеза берём сметану. Салат из кукурузы и фасоли",
    "Кукуруза, фасоль, сметана",
    "Смешать и заправить сметаной.",
    "10 минут",
    "#e9b497",
  ],
  [
    "books",
    "Книги о дизайне",
    "Список для чтения",
    "Типографика, модульные сетки и история книги.",
    "Собрать примеры книжных обложек.",
    "Дизайн",
    "#b8d5f7",
  ],
  [
    "hills",
    "Палитра гор",
    "Зелёный склон и тёплый свет",
    "Собрать палитру для обложки из оттенков пейзажа.",
    "Сохранить контраст между планами.",
    "Дизайн",
    "#ace2c9",
  ],
];
for (const [
  i,
  [name, title, subtitle, details, steps, tag, color],
] of examples.entries()) {
  await page.setContent(
    `<!doctype html><meta charset="utf-8"><style>body{margin:0;color:#19231f;font:30px/1.48 Arial}section{background:${color};padding:48px;height:340px}article{padding:42px 48px}h1{font: bold 74px/1.03 Georgia;margin:55px 0 0;letter-spacing:-3px}small{font-weight:bold;letter-spacing:1px}p{margin:22px 0}span{float:right}</style><section><small>${tag}<span>0${i + 1}</span></small><h1>${title}</h1></section><article><b>${subtitle}</b><p>${details}</p>${steps}</article>`,
  );
  await page.screenshot({
    path: "../server/demo/" + name + ".png",
    fullPage: true,
  });
}
await browser.close();
