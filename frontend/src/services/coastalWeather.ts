const fields = {
  air_temperature_c: "temperature_2m",
  relative_humidity_pct: "relative_humidity_2m",
  rainfall_mm: "precipitation",
  rainfall_probability_pct: "precipitation_probability",
  wind_speed_kmh: "wind_speed_10m",
  wind_direction_deg: "wind_direction_10m",
  solar_radiation_wm2: "shortwave_radiation",
  atmospheric_pressure_hpa: "surface_pressure",
  weather_code: "weather_code",
} as const;

const conditions: Record<number, string> = {
  0: "Clear Sky", 1: "Mainly Clear", 2: "Partly Cloudy", 3: "Overcast",
  45: "Fog", 48: "Freezing Fog", 51: "Light Drizzle", 53: "Drizzle", 55: "Heavy Drizzle",
  56: "Freezing Drizzle", 57: "Heavy Freezing Drizzle",
  61: "Light Rain", 63: "Moderate Rain", 65: "Heavy Rain",
  66: "Freezing Rain", 67: "Heavy Freezing Rain",
  71: "Light Snow", 73: "Snow", 75: "Heavy Snow", 77: "Snow Grains",
  80: "Light Showers", 81: "Rain Showers", 82: "Heavy Showers",
  85: "Snow Showers", 86: "Heavy Snow Showers",
  95: "Thunderstorm", 96: "Thunderstorm with Hail", 99: "Thunderstorm with Heavy Hail",
};

type CoastalWeather = Record<keyof typeof fields, number> & {
  timestamp_utc: string;
  weather_description: string;
  provider_name: string;
  is_simulated: false;
};

let cached: { weather: CoastalWeather; expires: number } | undefined;

export async function getCoastalWeather(): Promise<CoastalWeather> {
  if (cached && Date.now() < cached.expires) return cached.weather;
  const url = new URL("https://api.open-meteo.com/v1/forecast");
  url.search = new URLSearchParams({
    latitude: "14.4426",
    longitude: "79.9865",
    current: Object.values(fields).join(","),
    timezone: "GMT",
    forecast_days: "1",
  }).toString();
  const response = await fetch(url, {
    credentials: "omit",
    signal: AbortSignal.timeout(8_000),
  });
  if (!response.ok) throw new Error("Open-Meteo weather is unavailable");
  const current = (await response.json()).current;
  const readings = Object.fromEntries(
    Object.entries(fields).map(([target, source]) => [target, current?.[source]]),
  ) as Record<keyof typeof fields, number>;
  if (!Object.values(readings).every(Number.isFinite) || typeof current?.time !== "string") {
    throw new Error("Open-Meteo weather is incomplete");
  }
  const weather: CoastalWeather = {
    ...readings,
    timestamp_utc: new Date(current.time + "Z").toISOString(),
    weather_description: conditions[readings.weather_code] ?? "Variable Weather",
    provider_name: "Open-Meteo",
    is_simulated: false,
  };
  cached = { weather, expires: Date.now() + 300_000 };
  return weather;
}
