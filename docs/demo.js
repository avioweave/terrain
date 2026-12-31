import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { generateTerrain } from './lib/generator.js';
import { carveRiver } from './lib/rivers.js';
import { importCorrections } from './lib/corrections.js';
import { heightfieldToGeometry } from './lib/mesh.js';
import { TerrainLOD } from './lib/lod.js';

const canvas = document.getElementById('scene');
const statsEl = document.getElementById('stats');

let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
} catch (e) {
  document.querySelector('.nogl').hidden = false;
  throw e;
}
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.shadowMap.enabled = true;

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0d1b2a);
scene.fog = new THREE.Fog(0x0d1b2a, 400, 1400);

const camera = new THREE.PerspectiveCamera(55, 1, 0.5, 4000);
camera.position.set(80, 150, 240);

const controls = new OrbitControls(camera, canvas);
controls.target.set(0, 0, 0);
controls.enableDamping = true;

const hemi = new THREE.HemisphereLight(0xcfe3ff, 0x1a2a1a, 0.9);
scene.add(hemi);
const sun = new THREE.DirectionalLight(0xfff2cf, 1.4);
sun.position.set(300, 420, 120);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.camera.left = -400;
sun.shadow.camera.right = 400;
sun.shadow.camera.top = 400;
sun.shadow.camera.bottom = -400;
scene.add(sun);

const GRID_SIZE = 180; // samples per side
const SPACING = 3; // meters
const EXTENT = (GRID_SIZE - 1) * SPACING;

const groundMaterial = new THREE.MeshStandardMaterial({ color: 0x5b7a4a, flatShading: false, roughness: 0.95 });
const waterMaterial = new THREE.MeshPhysicalMaterial({ color: 0x2a6f9e, transparent: true, opacity: 0.82, roughness: 0.15, metalness: 0.0, transmission: 0.1 });

let terrainMesh = null;
let waterMesh = null;
let lodWireMesh = null;

function buildScene() {
  const seed = Number(document.getElementById('seed').value);
  const amplitude = Number(document.getElementById('amplitude').value);
  const ridge = Number(document.getElementById('ridge').value);
  const wantRiver = document.getElementById('river').checked;
  const wantCorrections = document.getElementById('corrections').checked;

  const hf = generateTerrain({
    cols: GRID_SIZE,
    rows: GRID_SIZE,
    spacing: SPACING,
    originX: -EXTENT / 2,
    originZ: -EXTENT / 2,
    seed,
    amplitude,
    featureScale: 260,
    octaves: 5,
    ridge,
  });

  let water = null;
  let riverPath = null;
  if (wantRiver) {
    const path = [];
    const bends = 4;
    for (let k = 0; k <= 160; k++) {
      const t = k / 160;
      const x = -EXTENT / 2 + t * EXTENT;
      const z = Math.sin(t * Math.PI * bends * 0.5 + seed) * EXTENT * 0.18;
      path.push({ x, z });
    }
    water = carveRiver(hf, path, { width: 14, depth: 6, bankWidth: 16, minDrop: 0.03 });
    riverPath = path;
  }

  if (wantCorrections) {
    fetch('../configs/corrections/raw/crooked-run-bridge.geojson')
      .then((r) => r.json())
      .then((geojson) => {
        // The source GeoJSON carries real absolute elevations (USGS GNIS,
        // ~140 m AMSL). This demo tile's own generated terrain uses a local
        // vertical datum centered near 0, the way a real sim tile stores
        // height relative to its own origin rather than absolute AMSL — so
        // re-datum the correction elevations into the tile's local frame
        // before blending, the same translation a real importer would do
        // using the tile's known AMSL-to-local offset.
        const LOCAL_DATUM_OFFSET_M = -140; // this tile's local "0" sits at ~140 m real AMSL
        const localized = {
          ...geojson,
          features: geojson.features.map((f) => ({
            ...f,
            properties: { ...f.properties, elevation_m: f.properties.elevation_m + LOCAL_DATUM_OFFSET_M },
          })),
        };
        importCorrections(hf, localized, { origin: { lon: -78.1822222, lat: 38.956499 }, defaultRadius: 25, strength: 0.9 });
        rebuildMeshes(hf, water, riverPath);
      })
      .catch(() => rebuildMeshes(hf, water, riverPath));
    return;
  }

  rebuildMeshes(hf, water, riverPath);
}

/** Build a ribbon mesh that follows the actual (possibly winding) river path at its water level. */
function buildWaterRibbon(path, water, width) {
  const half = width / 2;
  const positions = [];
  const uvs = [];
  for (let k = 0; k < path.length; k++) {
    const p = path[k];
    const prev = path[Math.max(0, k - 1)];
    const next = path[Math.min(path.length - 1, k + 1)];
    const dx = next.x - prev.x;
    const dz = next.z - prev.z;
    const len = Math.hypot(dx, dz) || 1;
    const nx = -dz / len;
    const nz = dx / len;
    const level = water.waterLevel(p.x, p.z) ?? 0;
    positions.push(p.x + nx * half, level, p.z + nz * half);
    positions.push(p.x - nx * half, level, p.z - nz * half);
    uvs.push(0, k / path.length, 1, k / path.length);
  }
  const indices = [];
  for (let k = 0; k < path.length - 1; k++) {
    const a = k * 2;
    const b = a + 1;
    const c = a + 2;
    const d = a + 3;
    indices.push(a, c, b, b, c, d);
  }
  const geom = new THREE.BufferGeometry();
  geom.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geom.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geom.setIndex(indices);
  geom.computeVertexNormals();
  return geom;
}

function rebuildMeshes(hf, water, riverPath) {
  if (terrainMesh) {
    scene.remove(terrainMesh);
    terrainMesh.geometry.dispose();
  }
  if (waterMesh) {
    scene.remove(waterMesh);
    waterMesh.geometry.dispose();
  }
  if (lodWireMesh) {
    scene.remove(lodWireMesh);
    lodWireMesh.geometry.dispose();
  }

  const geometry = heightfieldToGeometry(hf, { centered: false });
  terrainMesh = new THREE.Mesh(geometry, groundMaterial);
  terrainMesh.receiveShadow = true;
  terrainMesh.castShadow = true;
  scene.add(terrainMesh);

  if (water) {
    const waterGeom = buildWaterRibbon(riverPath, water, 13);
    waterMesh = new THREE.Mesh(waterGeom, waterMaterial);
    scene.add(waterMesh);
  }

  if (document.getElementById('lodWire').checked) {
    const lod = new TerrainLOD(hf, [1, 4, 8]);
    const coarse = lod.tiers[2];
    const wireGeom = heightfieldToGeometry(coarse, { centered: false });
    wireGeom.translate(0, 0.4, 0);
    lodWireMesh = new THREE.Mesh(wireGeom, new THREE.MeshBasicMaterial({ color: 0xffcc66, wireframe: true, transparent: true, opacity: 0.5 }));
    scene.add(lodWireMesh);
  }

  const [min, max] = hf.minMax();
  statsEl.textContent = `grid ${hf.cols}x${hf.rows} @ ${hf.spacing} m\nrelief ${(max - min).toFixed(1)} m (min ${min.toFixed(1)}, max ${max.toFixed(1)})\ntriangles ${(geometry.index.count / 3).toLocaleString()}`;
}

function resize() {
  const w = window.innerWidth;
  const h = window.innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);
resize();

document.getElementById('regen').addEventListener('click', buildScene);
for (const id of ['seed', 'amplitude', 'ridge', 'river', 'corrections', 'lodWire']) {
  document.getElementById(id).addEventListener('change', buildScene);
}

buildScene();

function animate() {
  requestAnimationFrame(animate);
  controls.update();
  renderer.render(scene, camera);
}
animate();
