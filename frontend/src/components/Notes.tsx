export function FixtureBanner({ notes }: { notes: string[] }) {
  const n = notes.find((x) => x.startsWith("FIXTURE DATA"));
  if (!n) return null;
  return (
    <div className="banner" role="note">
      <strong>Made-up data.</strong> {n.replace(/^FIXTURE DATA:\s*/, "")}
    </div>
  );
}

export function Notes({ notes }: { notes: string[] }) {
  const rest = notes.filter((x) => !x.startsWith("FIXTURE DATA"));
  return (
    <footer className="notes">
      <h2 className="section-label">About these numbers</h2>
      <ul className="plain-list">
        {rest.map((n, i) => <li key={i}>{n}</li>)}
      </ul>
      <p className="small muted">
        Station data: OpenAQ (original providers such as CPCB, DPCC and IMD are named per station). Forecast: Open-Meteo.com
        (CC BY 4.0), based on Copernicus CAMS. Ground locations: © OpenStreetMap contributors (ODbL). This is a decision aid,
        not health advice.
      </p>
    </footer>
  );
}
