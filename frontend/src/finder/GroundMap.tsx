// Leaflet map of search results. Loaded lazily (React.lazy) so the rest of the app doesn't pay for it.
// The result list is the primary, accessible view; the map mirrors it and never holds information
// the list doesn't.

import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo, useState } from "react";
import { Circle, MapContainer, Marker, TileLayer, Tooltip, useMap } from "react-leaflet";
import { categoryTone } from "../format";
import { hasForecast } from "./logic";
import type { AqiStandard, FinderGround, ResolvedLocation } from "./types";

/** OSM's standard tiles: fine for development and light use only (see the OSM tile usage policy).
 *  Production tile provider is the project owner's decision; override with VITE_MAP_TILE_URL. */
const TILE_URL = (import.meta.env.VITE_MAP_TILE_URL as string | undefined) ?? "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = (import.meta.env.VITE_MAP_TILE_ATTRIBUTION as string | undefined)
  ?? '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

function markerIcon(g: FinderGround, standard: AqiStandard, selected: boolean): L.DivIcon {
  // No forecast -> hollow grey "?" marker. Never coloured as if the air were clean.
  const tone = hasForecast(g) ? categoryTone(g.forecast.aqi_category, standard) : "unknown";
  const text = g.rank === null ? "?" : String(g.rank);
  return L.divIcon({
    className: "",
    html: `<span class="map-pin map-pin--${tone}${selected ? " map-pin--selected" : ""}" aria-hidden="true">${text}</span>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  });
}

function FitToResults({ centre, grounds, radiusKm }: { centre: ResolvedLocation; grounds: FinderGround[]; radiusKm: number }) {
  const map = useMap();
  useEffect(() => {
    const circle = L.latLng(centre.lat, centre.lon).toBounds(radiusKm * 2000);
    const bounds = grounds.reduce((b, g) => b.extend([g.location.lat, g.location.lon]), circle);
    map.fitBounds(bounds, { padding: [24, 24] });
  }, [map, centre, grounds, radiusKm]);
  return null;
}

function PanToSelected({ ground }: { ground: FinderGround | undefined }) {
  const map = useMap();
  useEffect(() => {
    if (ground) map.panTo([ground.location.lat, ground.location.lon], { animate: !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches });
  }, [map, ground]);
  return null;
}

/** A map created in a hidden pane (mobile List view) has the wrong size until told otherwise. */
function ResizeWhenShown({ visible }: { visible: boolean }) {
  const map = useMap();
  useEffect(() => { if (visible) map.invalidateSize(); }, [map, visible]);
  return null;
}

export default function GroundMap({ centre, grounds, radiusKm, standard, selectedId, onSelect, visible }: {
  centre: ResolvedLocation; grounds: FinderGround[]; radiusKm: number; standard: AqiStandard;
  selectedId: string | null; onSelect: (id: string) => void; visible: boolean;
}) {
  const [tileErrors, setTileErrors] = useState(0);
  const selected = grounds.find((g) => g.id === selectedId);
  const tileEvents = useMemo(() => ({ tileerror: () => setTileErrors((n) => n + 1) }), []);

  return (
    <div className="finder-map">
      <MapContainer center={[centre.lat, centre.lon]} zoom={12} className="finder-map__canvas" scrollWheelZoom={false}
                    aria-label={`Map of ${grounds.length} grounds near ${centre.label}`}>
        <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} eventHandlers={tileEvents} />
        <Circle center={[centre.lat, centre.lon]} radius={radiusKm * 1000} pathOptions={{ className: "map-radius" }} interactive={false} />
        {grounds.map((g) => (
          <Marker key={g.id} position={[g.location.lat, g.location.lon]} icon={markerIcon(g, standard, g.id === selectedId)}
                  title={`${g.rank === null ? "Not ranked" : `Rank ${g.rank}`}: ${g.name}`} keyboard
                  zIndexOffset={g.id === selectedId ? 1000 : 0} eventHandlers={{ click: () => onSelect(g.id) }}>
            <Tooltip direction="top" offset={[0, -14]}>{g.name}</Tooltip>
          </Marker>
        ))}
        <FitToResults centre={centre} grounds={grounds} radiusKm={radiusKm} />
        <PanToSelected ground={selected} />
        <ResizeWhenShown visible={visible} />
      </MapContainer>
      {tileErrors > 0 && (
        <p className="finder-map__notice" role="status">Some map tiles couldn't load. The list has every ground and its details.</p>
      )}
    </div>
  );
}
