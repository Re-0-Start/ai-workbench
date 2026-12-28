// Fixed offline entry point. stdin contains bounded numeric polygons only.
import { readFileSync } from 'node:fs';
import earcut, { flatten } from '../../vendor_js/node_modules/earcut/src/earcut.js';
const groups = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(groups.map(rings => {
  const { vertices, holes } = flatten(rings);
  return earcut(vertices, holes, 2);
})));
