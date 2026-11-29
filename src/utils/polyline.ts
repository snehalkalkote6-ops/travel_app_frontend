/**
 * Decodes an encoded polyline string (precision 1e5, standard Google/OTP encoding)
 * into GeoJSON [lon, lat] coordinates for MapLibre GL LineString rendering.
 * Also supports fallback semicolon-separated "lat,lon;lat,lon" strings if provided.
 */
export function decodePolylineToLonLat(encoded: string): Array<[number, number]> {
  const trimmed = encoded.trim();
  if (!trimmed) return [];

  if (trimmed.includes(';')) {
    return trimmed
      .split(';')
      .map((pair) => pair.split(',').map((n) => Number(n.trim())))
      .filter(([lat, lon]) => Number.isFinite(lat) && Number.isFinite(lon))
      .map(([lat, lon]) => [lon, lat] as [number, number]);
  }

  const coords: Array<[number, number]> = [];
  let index = 0;
  let lat = 0;
  let lon = 0;

  while (index < trimmed.length) {
    let shift = 0;
    let result = 0;
    let byte: number;
    do {
      if (index >= trimmed.length) return coords;
      byte = trimmed.charCodeAt(index++) - 63;
      result |= (byte & 0x1f) << shift;
      shift += 5;
    } while (byte >= 0x20);
    const dLat = result & 1 ? ~(result >> 1) : result >> 1;
    lat += dLat;

    shift = 0;
    result = 0;
    do {
      if (index >= trimmed.length) return coords;
      byte = trimmed.charCodeAt(index++) - 63;
      result |= (byte & 0x1f) << shift;
      shift += 5;
    } while (byte >= 0x20);
    const dLon = result & 1 ? ~(result >> 1) : result >> 1;
    lon += dLon;

    coords.push([lon / 1e5, lat / 1e5]);
  }

  return coords;
}
