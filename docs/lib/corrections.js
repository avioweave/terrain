// Correction import: blends real-world survey/field-trace observations
// (GeoJSON Points/LineStrings carrying an elevation-ish property) into a
// Heightfield, so a procedurally-generated terrain can be nudged toward
// ground truth at specific locations without regenerating the whole tile.

/**
 * Equirectangular local projection: converts GeoJSON lon/lat to local
 * meters around an origin lon/lat, matching how most small flight-sim
 * tiles are laid out (flat-earth approximation, fine at this scale).
 */
export function lonLatToLocal(lon, lat, originLon, originLat) {
  const R = 6378137; // WGS84 equatorial radius, meters
  const latRad = (originLat * Math.PI) / 180;
  const x = ((lon - originLon) * Math.PI / 180) * R * Math.cos(latRad);
  const z = -((lat - originLat) * Math.PI / 180) * R; // -Z = north, matches three.js "north is -Z" convention
  return [x, z];
}

function gaussianFalloff(distance, radius) {
  if (radius <= 0) return distance === 0 ? 1 : 0;
  const sigma = radius / 2.2;
  return Math.exp(-(distance * distance) / (2 * sigma * sigma));
}

/**
 * Apply a single correction feature's elevation at one point into the
 * heightfield, blended by a gaussian falloff out to `radius`.
 */
function applyPointCorrection(heightfield, worldX, worldZ, elevation, radius, strength) {
  const influence = radius * 1.5;
  const [i0, j0] = heightfield.gridCell(worldX - influence, worldZ - influence);
  const [i1, j1] = heightfield.gridCell(worldX + influence, worldZ + influence);
  for (let j = Math.min(j0, j1); j <= Math.max(j0, j1); j++) {
    for (let i = Math.min(i0, i1); i <= Math.max(i0, i1); i++) {
      const [wx, wz] = heightfield.worldPos(i, j);
      const d = Math.hypot(wx - worldX, wz - worldZ);
      if (d > influence) continue;
      const w = gaussianFalloff(d, radius) * strength;
      if (w <= 0) continue;
      const original = heightfield.get(i, j);
      heightfield.set(i, j, original + (elevation - original) * w);
    }
  }
}

/**
 * Import a GeoJSON FeatureCollection of field/survey corrections into a
 * Heightfield, in place.
 *
 * Supported feature shapes:
 *  - Point with properties.elevation_m (or .elevation / .ele): pulls the
 *    surface toward that elevation within `radius` meters, gaussian-falloff.
 *  - LineString with properties.elevation_m: same blend applied to every
 *    vertex along the line (e.g. a surveyed bridge deck or rail profile).
 *
 * Geometries are assumed to be in WGS84 lon/lat and are projected to the
 * heightfield's local meters via `origin` (defaults to the heightfield's
 * own origin, interpreted as lon/lat, if not given).
 *
 * @param {import('./heightfield.js').Heightfield} heightfield modified in place
 * @param {object} geojson a GeoJSON FeatureCollection (or single Feature)
 * @param {object} [opts]
 * @param {{lon:number, lat:number}} opts.origin lon/lat that maps to the heightfield's local (0,0)
 * @param {number} [opts.defaultRadius=15] meters, used when a feature has no `radius_m` property
 * @param {number} [opts.strength=1] 0..1, how fully corrections override generated terrain (1 = snap to survey)
 * @returns {{applied: number, skipped: number, features: Array<object>}} summary, one entry per applied feature
 */
export function importCorrections(heightfield, geojson, opts = {}) {
  const { origin, defaultRadius = 15, strength = 1 } = opts;
  if (!origin || typeof origin.lon !== 'number' || typeof origin.lat !== 'number') {
    throw new TypeError('importCorrections requires opts.origin = {lon, lat}');
  }

  const features = geojson.type === 'FeatureCollection' ? geojson.features : [geojson];
  let applied = 0;
  let skipped = 0;
  const report = [];

  for (const feature of features) {
    const props = feature.properties || {};
    const elevation = props.elevation_m ?? props.elevation ?? props.ele;
    const radius = props.radius_m ?? defaultRadius;
    const geom = feature.geometry;
    if (elevation == null || !geom) {
      skipped++;
      continue;
    }

    if (geom.type === 'Point') {
      const [lon, lat] = geom.coordinates;
      const [x, z] = lonLatToLocal(lon, lat, origin.lon, origin.lat);
      applyPointCorrection(heightfield, x, z, elevation, radius, strength);
      applied++;
      report.push({ id: props.id ?? null, type: 'Point', x, z, elevation_m: elevation, radius_m: radius });
    } else if (geom.type === 'LineString') {
      for (const [lon, lat] of geom.coordinates) {
        const [x, z] = lonLatToLocal(lon, lat, origin.lon, origin.lat);
        applyPointCorrection(heightfield, x, z, elevation, radius, strength);
      }
      applied++;
      report.push({ id: props.id ?? null, type: 'LineString', vertices: geom.coordinates.length, elevation_m: elevation, radius_m: radius });
    } else {
      skipped++;
    }
  }

  return { applied, skipped, features: report };
}
