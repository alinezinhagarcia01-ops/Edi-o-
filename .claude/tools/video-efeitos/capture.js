const puppeteer = require('./node_modules/puppeteer');
const path = require('path');
const fs = require('fs');

const args = process.argv.slice(2);
const opts = {};
for (let i = 0; i < args.length; i += 2) {
  opts[args[i].replace('--', '')] = args[i + 1];
}

const htmlPath = path.resolve(opts.html);
const outputDir = path.resolve(opts.output);
const duration = parseFloat(opts.duration);
const fps = parseInt(opts.fps || '30');
const width = parseInt(opts.width || '1080');
const height = parseInt(opts.height || '1920');
const totalFrames = Math.ceil(duration * fps);

fs.mkdirSync(outputDir, { recursive: true });

(async () => {
  const browser = await puppeteer.launch({
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-web-security', '--allow-file-access-from-files']
  });
  const page = await browser.newPage();
  await page.setViewport({ width, height, deviceScaleFactor: 1 });

  await page.goto('file://' + htmlPath, { waitUntil: 'networkidle0', timeout: 30000 });
  await page.evaluate(() => document.fonts.ready);

  console.log('Capturando ' + totalFrames + ' frames...');

  for (let frame = 0; frame < totalFrames; frame++) {
    const t = frame / fps;
    await page.evaluate(function(time) {
      if (window._tl) window._tl.seek(time, false);
    }, t);

    const framePath = path.join(outputDir, 'frame_' + String(frame).padStart(5, '0') + '.png');
    await page.screenshot({ path: framePath, omitBackground: true });

    if (frame % 30 === 0) {
      process.stdout.write('\r[' + Math.round((frame / totalFrames) * 100) + '%] frame ' + frame + '/' + totalFrames);
    }
  }

  console.log('\nCaptura concluida.');
  await browser.close();
})();
