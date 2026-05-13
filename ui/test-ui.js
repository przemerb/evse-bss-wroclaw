const puppeteer = require('puppeteer');

(async () => {
  const browser = await puppeteer.launch({
    headless: 'new',
    executablePath: '/usr/bin/chromium',
    args: ['--no-sandbox', '--disable-setuid-sandbox'],
  });
  const page = await browser.newPage();

  console.log('Testing http://localhost:5183/ ...');
  try {
    await page.goto('http://localhost:5183/', { waitUntil: 'networkidle0', timeout: 15000 });
    await page.waitForTimeout(3000);

    const html = await page.content();
    const hasRoot = html.includes('id="root"');
    const hasContent = html.length > 2000;
    const title = await page.title();

    console.log('Title:', title);
    console.log('Has root:', hasRoot);
    console.log('Content length:', html.length);

    const logs = await page.evaluate(() => {
      return window.consoleLogs || [];
    });

    // Check for React errors
    const errors = await page.evaluate(() => {
      const errs = [];
      window.addEventListener('error', e => errs.push(e.message));
      return errs;
    });

    console.log('Errors:', errors.length > 0 ? errors : 'None');

    if (html.includes('EVSE') || html.includes('Mapa')) {
      console.log('✓ Page appears to render correctly');
    } else {
      console.log('✗ Page may be blank - checking screenshot...');
      await page.screenshot({ path: '/tmp/ui-test.png' });
      console.log('Screenshot saved to /tmp/ui-test.png');
    }
  } catch (e) {
    console.error('Error:', e.message);
  }

  await browser.close();
})();
