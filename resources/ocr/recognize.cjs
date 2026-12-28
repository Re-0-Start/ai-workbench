'use strict';
// The host passes length-prefixed, re-encoded PNGs on stdin. No paths or
// JavaScript from the input project reach the loader or the Tesseract API.
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
globalThis.fetch = undefined;
const makeCore = require('./tesseract-core-simd-lstm.js');

const read = (name) => fs.readFileSync(path.join(__dirname, name));
const check = (ok) => { if (!ok) throw Error('OCR failed'); };

async function main() {
  const [language, psm, dpi, mode] = process.argv.slice(2);
  check(['eng', 'chi_sim', 'chi_sim+eng', 'eng+chi_sim'].includes(language));
  check(['3', '6', '7', '8', '11'].includes(psm) && ['image', 'pdf'].includes(mode));
  check(Number.isInteger(+dpi) && +dpi >= 70 && +dpi <= 600);
  const input = fs.readFileSync(0);
  check(input.length > 4 && input.length <= 96 * 1024 * 1024);
  const m = await makeCore({
    wasmBinary: read('tesseract-core-simd-lstm.wasm'),
    tesseractProgress() {}, print() {}, printErr() {}
  });
  for (const lang of language.split('+')) {
    const model = zlib.gunzipSync(read(lang + '.traineddata.gz'), {maxOutputLength: 8 * 1024 * 1024});
    m.FS.writeFile('/' + lang + '.traineddata', model);
  }
  const api = new m.TessBaseAPI();
  check(api.Init('/', language, 1) === 0);
  api.SetPageSegMode(+psm);
  const pdf = mode === 'pdf' ? new m.TessPDFRenderer('document', '/', false) : null;
  if (pdf) check(pdf.BeginDocument('OCR'));
  const pages = [];
  let offset = 0, total = 0;
  while (offset < input.length) {
    const length = input.readUInt32BE(offset);
    offset += 4;
    check(length > 24 && offset + length <= input.length && pages.length < 12);
    m.FS.writeFile('/input', input.subarray(offset, offset + length));
    offset += length;
    check(api.SetImageFile(1, 0) === 0);
    api.SetSourceResolution(+dpi);
    check(api.Recognize(null) === 0);
    const text = api.GetUTF8Text();
    const tsv = api.GetTSVText();
    total += Buffer.byteLength(text) + Buffer.byteLength(tsv);
    check(total <= 4 * 1024 * 1024);
    pages.push({text, tsv, confidence: api.MeanTextConf()});
    if (pdf) check(pdf.AddImage(api));
    api.Clear();
    m.FS.unlink('/input');
  }
  if (pdf) check(pdf.EndDocument());
  const document = pdf && m.FS.readFile('/document.pdf');
  if (pdf) check(document.length <= 128 * 1024 * 1024);
  const output = JSON.stringify({version: api.Version(), pages});
  api.End();
  m.destroy(api);
  if (pdf) m.destroy(pdf);
  process.stdout.write(output + '\n');
  if (document) process.stdout.write(document);
}

main().catch(() => { process.exitCode = 1; });
