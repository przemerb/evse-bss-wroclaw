const puppeteer = require('puppeteer');

(async () => {
  const browser = await puppeteer.launch({ headless: 'new', executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] });
  const page = await browser.newPage();
  await page.goto('http://localhost:5173/', { waitUntil: 'networkidle0', timeout: 15000 });
  await new Promise(r => setTimeout(r, 3000));

  // Click 'Generuj Siatkę H3' button
  const buttons = await page.$$('button');
  for (const btn of buttons) {
    const text = await btn.evaluate(el => el.innerText);
    if (text.includes('Generuj')) {
      await btn.click();
      console.log('Clicked:', text);
      break;
    }
  }

  await new Promise(r => setTimeout(r, 10000));

  // Check console logs for H3
  const pageText = await page.evaluate(() => document.body.innerText);
  console.log('Contains Heksagonów:', pageText.includes('Heksagonów'));
  console.log('Contains 422:', pageText.includes('422'));

  await browser.close();
})();
