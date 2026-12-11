#!/usr/bin/env node
import { NAME, VERSION } from '../src/constants.mjs';
import { serve } from '../src/server.mjs';
import { blockedKey } from '../src/tools.mjs';

const args = process.argv.slice(2);
if (args.length === 0) {
  try { await serve(process.stdin, process.stdout); }
  catch { process.stderr.write('MCP stdio failed.\n'); process.exitCode = 1; }
} else if (args.length === 1 && args[0] === '--version') {
  process.stdout.write(`${NAME} ${VERSION}\n`);
} else if (args.length === 1 && args[0] === '--help') {
  process.stdout.write('Usage: retain-mcp [--help | --version]\nRun without flags to start the MCP server over stdio.\n');
} else {
  process.stderr.write(args.some((arg) => blockedKey(arg.split('=')[0]))
    ? 'Credential, signature and broadcast flags are forbidden.\n' : 'Unsupported arguments. See retain-mcp --help.\n');
  process.exitCode = 2;
}
