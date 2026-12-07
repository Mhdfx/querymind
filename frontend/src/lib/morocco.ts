// Simplified outline of the Kingdom of Morocco (including the southern provinces), [lon, lat] WGS84.
// Hand-traced at low resolution (~45 vertices): enough as a backdrop for plotting cities, not for
// cartography. Registered once with echarts.registerMap("qm-morocco", …) by Chart.tsx.

const RING: [number, number][] = [
  // Mediterranean coast, east → west
  [-2.21, 35.09],
  [-2.97, 35.43],
  [-3.4, 35.2],
  [-3.93, 35.25],
  [-4.67, 35.21],
  [-5.27, 35.62],
  [-5.4, 35.92],
  [-5.8, 35.8],
  [-5.93, 35.79],
  // Atlantic coast, north → south
  [-6.03, 35.47],
  [-6.16, 35.19],
  [-6.58, 34.32],
  [-6.84, 34.03],
  [-7.62, 33.6],
  [-8.5, 33.26],
  [-9.28, 32.54],
  [-9.25, 32.3],
  [-9.78, 31.5],
  [-9.89, 30.63],
  [-9.62, 30.42],
  [-10.18, 29.37],
  [-11.33, 28.49],
  [-12.92, 27.94],
  [-13.4, 27.15],
  [-14.49, 26.13],
  [-14.85, 24.9],
  [-15.95, 23.7],
  [-16.35, 22.55],
  [-17.05, 20.77],
  // southern and eastern land borders
  [-16.95, 21.33],
  [-13.0, 21.33],
  [-12.0, 23.45],
  [-12.0, 26.0],
  [-8.67, 26.0],
  [-8.67, 27.67],
  [-8.67, 28.75],
  [-7.6, 29.4],
  [-5.6, 29.75],
  [-4.6, 30.2],
  [-3.6, 30.95],
  [-3.6, 31.4],
  [-2.9, 31.6],
  [-1.25, 32.1],
  [-1.2, 32.7],
  [-1.5, 33.6],
  [-1.75, 34.1],
  [-1.8, 34.7],
  [-2.21, 35.09],
];

export const MOROCCO_GEOJSON = {
  type: "FeatureCollection" as const,
  features: [
    {
      type: "Feature" as const,
      properties: { name: "Maroc" },
      geometry: { type: "Polygon" as const, coordinates: [RING] },
    },
  ],
};

export const MOROCCO_MAP = "qm-morocco";
