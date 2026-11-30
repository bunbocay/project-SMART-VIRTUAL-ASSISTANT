"""Behavioral check: comparison must allow both bounded solver budgets."""
import shutil
import subprocess
from pathlib import Path
import pytest


def test_compare_has_budget_for_b_and_c():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is required for frontend acceptance')
    module = (Path(__file__).resolve().parents[1] / 'static/v3/shared/api-client.js').as_uri()
    script = f"""
import assert from 'node:assert/strict';
let budgets=[];
globalThis.setTimeout = (fn,ms) => {{budgets.push(ms); return budgets.length;}};
globalThis.clearTimeout = () => {{}};
let requests=[];
globalThis.fetch = async (url, opts) => {{
  requests.push([url,opts.method]);
  return new Response('{{"test":true}}',{{status:200,headers:{{'Content-Type':'application/json'}}}});
}};
const {{api}} = await import('{module}');
await api.compareAllocation(.5);
await api.createRun({{algorithm:'C',alpha:.5}});
await api.getSnapshot();
assert.deepEqual(requests,[['/api/v3/allocation/compare?alpha=0.5','GET'],['/api/v3/allocation/runs','POST'],['/api/v3/allocation/snapshot','GET']]);
assert.deepEqual(budgets,[70000,35000,20000]);
"""
    proc = subprocess.run([node,'--input-type=module','-e',script],capture_output=True,text=True,timeout=15)
    assert proc.returncode==0,proc.stdout+proc.stderr
