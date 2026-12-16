"""複数の画像の撮影場所を 1 枚の地図に出す(画面なしの部分)。

- 地図ページ(HTML): OpenStreetMap + Leaflet をブラウザで開く。キー不要・無料。ピンから Google マップへ飛べる。
- KML: Google マイマップ(無料)などに読み込める形式。
"""
from __future__ import annotations

import html
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl

from .photoextras import gps_of


@dataclass
class Spot:
    path: Path
    lat: float
    lon: float
    when: datetime | None = None


def collect(paths: list[Path]) -> list[Spot]:
    """位置情報のある画像だけ。撮影日の順。"""
    from .ops import get_date_taken
    out = []
    for p in paths:
        g = gps_of(p)
        if g:
            out.append(Spot(Path(p), g[0], g[1], get_date_taken(p)))
    out.sort(key=lambda s: (s.when or datetime.max, s.path.name))
    return out


def google_url(lat: float, lon: float) -> str:
    return f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"


def build_html(spots: list[Spot], title: str = "撮影場所") -> str:
    data = [{"lat": s.lat, "lon": s.lon, "name": s.path.name,
             "when": s.when.strftime("%Y-%m-%d %H:%M") if s.when else "",
             "img": QUrl.fromLocalFile(str(s.path)).toString(), "g": google_url(s.lat, s.lon)} for s in spots]
    js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    t = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><title>{t}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
html, body {{ margin: 0; height: 100%; font-family: "Yu Gothic UI", "Meiryo", sans-serif; }}
#wrap {{ display: flex; height: 100%; }}
#list {{ width: 260px; overflow: auto; border-right: 1px solid #ddd; font-size: 13px; }}
#list h1 {{ font-size: 15px; margin: 10px 12px; }}
#list div.item {{ display: flex; gap: 8px; align-items: center; padding: 6px 10px; cursor: pointer; }}
#list div.item:hover {{ background: #eef3ff; }}
#list img {{ width: 48px; height: 48px; object-fit: cover; border-radius: 4px; background: #eee; }}
#list small {{ color: #777; display: block; }}
#map {{ flex: 1; }}
.pop img {{ max-width: 220px; max-height: 180px; display: block; margin-bottom: 4px; }}
</style></head>
<body><div id="wrap"><div id="list"><h1>{t}({len(spots)} 枚)</h1></div><div id="map"></div></div>
<script>
const spots = {js};
const map = L.map('map');
// OpenStreetMap 本家や CARTO は、PC 内のファイル(file://)から開くと配信を断るので、断らない配信元を使う
const esri = 'https://server.arcgisonline.com/ArcGIS/rest/services/';
const layers = {{
  '地図': L.tileLayer(esri + 'World_Street_Map/MapServer/tile/{{z}}/{{y}}/{{x}}',
    {{maxZoom: 19, attribution: 'Tiles &copy; Esri'}}),
  '航空写真': L.tileLayer(esri + 'World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}',
    {{maxZoom: 19, attribution: 'Tiles &copy; Esri, Maxar, Earthstar Geographics'}}),
  'OpenStreetMap': L.tileLayer('https://tile.openstreetmap.de/{{z}}/{{x}}/{{y}}.png',
    {{maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}}),
}};
layers['地図'].addTo(map);
L.control.layers(layers).addTo(map);
const esc = s => s.replace(/[&<>"]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[c]));
const markers = [];
const list = document.getElementById('list');
spots.forEach((s, i) => {{
  const html = `<div class="pop"><img src="${{s.img}}"><b>${{esc(s.name)}}</b><br>${{esc(s.when)}}<br>` +
               `<a href="${{s.g}}" target="_blank">Google マップで開く</a></div>`;
  const m = L.marker([s.lat, s.lon], {{title: s.name}}).addTo(map).bindPopup(html);
  markers.push(m);
  const d = document.createElement('div');
  d.className = 'item';
  d.innerHTML = `<img src="${{s.img}}"><span>${{esc(s.name)}}<small>${{esc(s.when)}}</small></span>`;
  d.onclick = () => {{ map.setView([s.lat, s.lon], Math.max(map.getZoom(), 15)); m.openPopup(); }};
  list.appendChild(d);
}});
if (spots.length > 1) {{
  L.polyline(spots.map(s => [s.lat, s.lon]), {{color: '#3b82f6', weight: 2, opacity: 0.5, dashArray: '4 6'}}).addTo(map);
  map.fitBounds(L.latLngBounds(spots.map(s => [s.lat, s.lon])).pad(0.15));
}} else if (spots.length === 1) {{
  map.setView([spots[0].lat, spots[0].lon], 15);
}}
</script></body></html>
"""


def build_kml(spots: list[Spot], title: str = "撮影場所") -> str:
    def e(s):
        return html.escape(s, quote=False)
    marks = []
    for s in spots:
        when = s.when.strftime("%Y-%m-%d %H:%M") if s.when else ""
        ts = f"<TimeStamp><when>{s.when.strftime('%Y-%m-%dT%H:%M:%S')}</when></TimeStamp>" if s.when else ""
        marks.append(f"""  <Placemark>
    <name>{e(s.path.name)}</name>
    <description>{e(when)}</description>{ts}
    <Point><coordinates>{s.lon},{s.lat},0</coordinates></Point>
  </Placemark>""")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2">\n<Document>\n'
            f"  <name>{e(title)}</name>\n" + "\n".join(marks) + "\n</Document>\n</kml>\n")


def write_html(spots: list[Spot], title: str = "撮影場所") -> Path:
    d = Path(tempfile.gettempdir()) / "ImageViewerApp_map"
    d.mkdir(exist_ok=True)
    f = d / f"map_{os.getpid()}.html"
    f.write_text(build_html(spots, title), encoding="utf-8")
    return f
