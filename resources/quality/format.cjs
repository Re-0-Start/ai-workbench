"use strict";

// Only the installed copy of Prettier. No config discovery or project plugins.
const prettier = require("./node_modules/prettier/index.cjs");
const { readFileSync } = require("node:fs");

async function main() {
  const { source, parser, suffix, width, indent, single, semi } = JSON.parse(
    readFileSync(0, "utf8"),
  );
  const formatted = await prettier.format(source, {
    parser,
    filepath: "input" + suffix,
    printWidth: width,
    tabWidth: indent,
    singleQuote: single,
    semi,
    endOfLine: "auto",
    plugins: [],
  });
  if (Buffer.byteLength(formatted, "utf8") > 1048576) {
    process.exitCode = 3;
    return;
  }
  process.stdout.write(formatted);
}

// Parser exceptions can quote source. Report coordinates alone to the parent.
main().catch((err) => {
  const { line, column } = err?.loc?.start || {};
  if (Number.isInteger(line) && Number.isInteger(column)) {
    process.stdout.write(JSON.stringify({ line, column }));
  }
  process.exitCode = 2;
});
