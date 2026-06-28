import asyncio, json
from bot.browser.context import open_site_context

async def main():
    url = "https://www.cian.ru/cat.php?deal_type=sale&engine_version=2&offer_type=flat&region=1&maxprice=19700000&minarea=44&foot_min=12&only_foot=2&floornl=2&incity=1&object_type%5B0%5D=2"  # secondary
    async with open_site_context("cian") as (ctx, _):
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=120000)
        await page.wait_for_timeout(2500)
        link = await page.eval_on_selector('[data-name="CardComponent"] a[href*="/sale/flat/"]', 'el => el.href')
        await page.goto(link.split('?')[0], wait_until="domcontentloaded", timeout=120000)
        await page.wait_for_timeout(4000)
        snippet = await page.evaluate("""() => {
          const t = document.body.innerText;
          const lines = t.split('\\n').filter(l => /лифт|плит|газ|элект/i.test(l)).slice(0, 25);
          return lines;
        }""")
        print(json.dumps(snippet, ensure_ascii=False, indent=2))

asyncio.run(main())
