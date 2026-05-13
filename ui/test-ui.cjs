const puppeteer = require('puppeteer');

const UI_URL = process.env.UI_URL || 'http://localhost:5173/';

(async () => {
  const browser = await puppeteer.launch({
    headless: 'new',
    executablePath: '/usr/bin/chromium',
    args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });
  const page = await browser.newPage();

  const errors = [];
  page.on('console', msg => errors.push({type: msg.type(), text: msg.text()}));
  page.on('pageerror', err => errors.push({type: 'pageerror', text: err.message}));
  page.on('response', res => {
    if (res.status() >= 400 && !res.url().includes('favicon')) {
      errors.push({type: `HTTP ${res.status()}`, text: res.url()});
    }
  });

  console.log(`Testing ${UI_URL} ...`);
  try {
    await page.goto(UI_URL, { waitUntil: 'networkidle0', timeout: 15000 });
    await new Promise(r => setTimeout(r, 5000));

    const title = await page.title();
    console.log('Title:', title);

    const rootContent = await page.evaluate(() => document.getElementById('root')?.innerHTML || 'EMPTY');
    console.log('Root HTML length:', rootContent.length);
    console.log('Root HTML (first 500 chars):', rootContent.substring(0, 500));

    if (errors.length) {
      console.log('\nErrors:');
      errors.forEach(e => console.log(`  [${e.type}] ${e.text.substring(0, 120)}`));
    }
  } catch (e) {
    console.error('Error:', e.message);
  }

  await browser.close();
})();
