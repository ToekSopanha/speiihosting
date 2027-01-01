const {test} = require('node:test');
const assert = require('node:assert/strict');
const {spawnSync} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

test('npm launcher forwards commands to the installed Python core', (context) => {
  // The launcher may install into the home folder. A test must never do that to a real one.
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'speiihosting-npm-'));
  context.after(() => fs.rmSync(home, {recursive: true, force: true}));
  const python = process.env.SPEIIHOSTING_PYTHON || path.resolve('.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
  const result = spawnSync(process.execPath, ['dist/speiihos.cjs', '--version'], {
    encoding: 'utf8', env: {...process.env, SPEIIHOSTING_PYTHON: python, SPEIIHOSTING_HOME: home},
  });
  assert.equal(result.status, 0, result.stderr);
  // stdout may contain pip install progress lines before the version; take the last non-empty line.
  const lastLine = result.stdout.trim().split('\n').pop().trim();
  assert.equal(lastLine, require('../package.json').version);
});
