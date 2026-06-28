"""Probe Cian detail facts."""
import asyncio
import json
from bot.browser.context import open_site_context

URL = "https://www.cian.ru/cat.php?deal_type=sale&engine_version=2&offer_type=flat&region=1&maxprice=19700000&minarea=44&foot_min=12&only_foot=2&floornl=2&incity=1"

async def main():
    async with open_site_context("cian") as (ctx, _):
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(URL, wait_until="domcontentloaded", timeout=120000)
        await page.wait_for_timeout(2000)
        link = await page.eval_on_selector('[data-name="CardComponent"] a[href*="/sale/flat/"]', 'el => el.href')
        await page.goto(link.split('?')[0], wait_until="domcontentloaded", timeout=120000)
        await page.wait_for_timeout(3000)
        data = await page.evaluate("""() => {
          const facts = [];
          document.querySelectorAll('[data-name="ObjectFactItem"], [data-name="OfferFactItem"], [data-name="OfferSummaryInfoItem"]').forEach(el => {
            facts.push(el.innerText.trim());
          });
          // expand "О квартире" section if collapsed
          const btn = [...document.querySelectorAll('button, span')].find(x => (x.innerText||'').includes('О квартире'));
          if (btn) btn.click();
          return { facts, body: document.body.innerText.slice(0, 15000) };
        }""")
        await page.wait_for_timeout(1000)
        data2 = await page.evaluate("""() => {
          const out = [];
          document.querySelectorAll('li, div, span').forEach(el => {
            const t = (el.innerText||'').trim();
            if (/лифт|плит|газ|элект/i.test(t) && t.length < 80) out.push(t);
          });
          return [...new Set(out)].slice(0, 30);
        }""")
        print(json.dumps({"facts": data.get("facts"), "keywords": data2}, ensure_ascii=False, indent=2))

asyncio.run(main())
