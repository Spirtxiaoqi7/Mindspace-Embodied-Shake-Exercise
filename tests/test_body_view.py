"""Exercise the actual Three.js scene without a display or network requests."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from mese.body import BodyWorld
from mese.body.audit import OPEN, SHOULDER

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
VIEW = r"""
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const local = async path => import('data:text/javascript;base64,' + (await readFile(path)).toString('base64'));
const T = await local('mese/hand/web/vendor/three.module.js');
const {createBody} = await local('mese/body/view.js');
let raw = '';
for await (const chunk of process.stdin) raw += chunk;
const [spec, neutral, post, blocked, released] = JSON.parse(raw);
globalThis.fetch = async path => {
  assert.match(path, /^\/(model|body\/assets)\/[\w.]+$/);
  const bytes = await readFile('mese' + path.replace('/model/', '/hand/model/'));
  return {ok: true, json: () => JSON.parse(bytes.toString()),
          arrayBuffer: () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)};
};
const scene = new T.Scene();
const view = await createBody(T, scene, spec);
const group = view.group;
const meshes = new Map(), geometries = new Set(), disposed = new Set();
group.traverse(m => {
  if (m.isMesh) {
    if (m.name) meshes.set(m.name, m);
    geometries.add(m.geometry);
    m.geometry.addEventListener('dispose', e => disposed.add(e.target));
  }
});
const material = key => meshes.get(key).material;
view.update(neutral);
assert.equal(group.getObjectByName('fixture').visible, false);
const tip = material('rh_index_distal'), chest = material('torso_link');
const face = material('head_link'), boot = material('left_ankle_roll_link');
view.update(post);
group.updateMatrixWorld(true);
for (let i=0; i<spec.links.length; i++) {
  const part = group.children[i], p = post.poses[i];
  assert.equal(part.name, spec.links[i]);
  assert.deepEqual(part.position.toArray(), p.slice(0,3));
  assert.deepEqual(part.quaternion.toArray(), [p[4],p[5],p[6],p[3]]);
}
assert.notEqual(material('rh_index_distal'), tip);
assert.equal(material('left_ankle_roll_link'),boot);
const bar = group.getObjectByName('fixture'), f = post.fixture;
const box = new T.Box3().setFromObject(bar,true);
assert(bar.visible);
assert(box.min.distanceTo(new T.Vector3(f.x-f.radius, f.y-f.radius, 0)) < 1e-7);
assert(box.max.distanceTo(new T.Vector3(f.x+f.radius, f.y+f.radius, f.height)) < 1e-7);
view.update(blocked);
assert.notEqual(material('torso_link'), chest);
assert.equal(material('head_link'), face);
assert.equal(material('rh_index_distal'), tip);
view.update(released);
assert.equal(material('torso_link'), chest);
assert.equal(bar.visible,false);
view.dispose();
assert.equal(scene.children.length,0);
assert.deepEqual(disposed,geometries);
"""


@unittest.skipUnless(NODE, "Node.js is optional for headless Three.js checks")
class ViewTests(unittest.TestCase):
    def test_articulation_contacts_fixture_and_dispose(self):
        world = BodyWorld()
        frames = [world.spec(), world.snapshot()]
        world.fixture(True)
        world.step(0.6, OPEN)
        world.apply({SHOULDER: -0.27})
        world.step(0.6, OPEN)
        frames.append(world.snapshot())
        world.fixture(False)
        world.reset()
        world.apply({"right_shoulder_roll_joint": 0.3})
        world.step(0.6, OPEN)
        frames.append(world.snapshot())
        world.reset()
        frames.append(world.snapshot())
        proc = subprocess.run(
            [NODE, "--input-type=module", "-e", VIEW],
            cwd=ROOT,
            timeout=30,
            input=json.dumps(frames, allow_nan=False).encode(),
            check=False,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-1000:].decode(errors="replace"))
