import json
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

from osm_radares import (  # noqa: E402
    asignar_limites, clase_camara, en_zona, leer_enforcement, limite_de_via, parsear_maxspeed, radares_osm,
)


def secuencia(entidades):
    f = tempfile.NamedTemporaryFile("w", suffix=".geojsonseq", delete=False, encoding="utf-8")
    for e in entidades:
        f.write("\x1e" + json.dumps(e) + "\n")
    f.close()
    return Path(f.name)


def via(coords, **tags):
    return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords}, "properties": tags}


def radar_fijo(lon, lat):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"id": "dgt:x", "tipo": "fijo", "limite": None}}


class MaxspeedTest(unittest.TestCase):
    def test_valores(self):
        self.assertEqual(parsear_maxspeed("120"), 120)
        self.assertEqual(parsear_maxspeed("ES:urban"), 50)
        self.assertEqual(parsear_maxspeed("ES:rural"), 90)
        self.assertEqual(parsear_maxspeed("30 mph"), 48)
        self.assertIsNone(parsear_maxspeed("none"))
        self.assertIsNone(parsear_maxspeed("signals"))
        self.assertIsNone(parsear_maxspeed(None))

    def test_sentidos_y_generico(self):
        self.assertEqual(limite_de_via({"maxspeed:forward": "100", "maxspeed:backward": "80"}), (80, True))
        self.assertEqual(limite_de_via({"highway": "motorway"}), (120, False))
        self.assertEqual(limite_de_via({"highway": "footway"}), (None, False))


class LimitesTest(unittest.TestCase):
    def test_elige_la_via_mas_cercana(self):
        # Radar en (-3.7, 40.0); autovía a ~10 m al norte con 120 y vía de servicio a ~30 m al sur con 50
        vias = secuencia([
            via([[-3.71, 40.00009], [-3.69, 40.00009]], highway="motorway", maxspeed="120"),
            via([[-3.71, 39.99973], [-3.69, 39.99973]], highway="secondary", maxspeed="50"),
            via([[-3.71, 40.01], [-3.69, 40.01]], highway="primary", maxspeed="70"),
        ])
        radares = [radar_fijo(-3.7, 40.0)]
        estad = asignar_limites(radares, vias)
        self.assertEqual(radares[0]["properties"]["limite"], 120)
        self.assertEqual(estad["exactos"], 1)

    def test_sin_maxspeed_queda_aproximado(self):
        vias = secuencia([via([[-3.71, 40.0001], [-3.69, 40.0001]], highway="trunk")])
        radares = [radar_fijo(-3.7, 40.0)]
        asignar_limites(radares, vias)
        p = radares[0]["properties"]
        self.assertIsNone(p["limite"])
        self.assertEqual(p["limite_aprox"], 100)

    def test_lejos_no_asigna(self):
        vias = secuencia([via([[-3.71, 40.002], [-3.69, 40.002]], highway="motorway", maxspeed="120")])
        radares = [radar_fijo(-3.7, 40.0)]
        estad = asignar_limites(radares, vias)
        self.assertIsNone(radares[0]["properties"]["limite"])
        self.assertEqual(estad["sin_limite"], 1)


class RumboTest(unittest.TestCase):
    def test_autovia_de_un_sentido(self):
        vias = secuencia([via([[-3.71, 40.0001], [-3.69, 40.0001]], highway="motorway", maxspeed="120")])
        radares = [radar_fijo(-3.7, 40.0)]
        asignar_limites(radares, vias)
        p = radares[0]["properties"]
        self.assertAlmostEqual(p["rumbo"], 90, delta=1)
        self.assertFalse(p["doble_sentido"])

    def test_oneway_al_reves(self):
        vias = secuencia([via([[-3.71, 40.0001], [-3.69, 40.0001]], highway="primary", oneway="-1")])
        radares = [radar_fijo(-3.7, 40.0)]
        asignar_limites(radares, vias)
        self.assertAlmostEqual(radares[0]["properties"]["rumbo"], 270, delta=1)
        self.assertFalse(radares[0]["properties"]["doble_sentido"])

    def test_dos_calzadas_igual_de_cerca_es_dudoso(self):
        # Calzada este a 10 m al norte y calzada oeste a 15 m al sur
        vias = secuencia([
            via([[-3.71, 40.00009], [-3.69, 40.00009]], highway="motorway"),
            via([[-3.69, 39.99987], [-3.71, 39.99987]], highway="motorway"),
        ])
        radares = [radar_fijo(-3.7, 40.0)]
        asignar_limites(radares, vias)
        self.assertTrue(radares[0]["properties"]["doble_sentido"])

    def test_carretera_de_doble_sentido(self):
        vias = secuencia([via([[-3.7001, 39.99], [-3.7001, 40.01]], highway="secondary", maxspeed="90")])
        radares = [radar_fijo(-3.7, 40.0)]
        asignar_limites(radares, vias)
        p = radares[0]["properties"]
        self.assertAlmostEqual(p["rumbo"], 0, delta=1)
        self.assertTrue(p["doble_sentido"])
        self.assertEqual(p["limite"], 90)


class ZonasTest(unittest.TestCase):
    zona = {"type": "Feature", "properties": {"id": "cataluna"},
            "geometry": {"type": "Polygon", "coordinates": [[[0, 40], [3, 40], [3, 43], [0, 43], [0, 40]]]}}

    def test_en_zona(self):
        self.assertEqual(en_zona([self.zona], 2.17, 41.38), "cataluna")
        self.assertIsNone(en_zona([self.zona], -3.7, 40.4))

    def test_radares_osm_de_toda_espana_sin_duplicar_la_dgt(self):
        camaras = secuencia([
            # Barcelona (Cataluña)
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [2.17, 41.38]},
             "properties": {"@id": 123, "highway": "speed_camera", "maxspeed": "80"}},
            # Madrid, sin radar DGT cerca: se queda (muchos municipales solo están en OSM)
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-3.7, 40.4]},
             "properties": {"@id": 456, "highway": "speed_camera"}},
            # A ~60 m de un radar fijo de la DGT: es el mismo, se quita
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-4.0007, 40.5]},
             "properties": {"@id": 789, "highway": "speed_camera"}},
            # A ~110 m del final de un tramo de la DGT: se quita
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-5.0, 41.001]},
             "properties": {"@id": 999, "highway": "speed_camera"}},
        ])
        dgt = [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-4.0, 40.5]}, "properties": {"id": "dgt:f"}},
            {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[-5.1, 40.95], [-5.0, 41.0]]},
             "properties": {"id": "dgt:t"}},
        ]
        osm, semaforos, duplicados = radares_osm(camaras, [self.zona], dgt)
        self.assertEqual(semaforos, [])
        self.assertEqual([r["properties"]["id"] for r in osm], ["osm:123", "osm:456"])
        self.assertEqual([r["properties"]["zona"] for r in osm], ["cataluna", "resto"])
        self.assertEqual(osm[0]["properties"]["limite"], 80)
        self.assertEqual(duplicados, 2)

class EnforcementTest(unittest.TestCase):
    """Relaciones type=enforcement de OSM: qué controla cada cámara y en qué sentido."""

    OPL = "\n".join([
        # Cámara de semáforo en León (Paseo Condesa de Sagasta), sentido noroeste
        "n7936773336 v2 dV c0 t2024-11-21T00:28:53Z i0 u Tdirection=325,highway=speed_camera,maxspeed=50 x-5.5794111 y42.5982876",
        "n12360445637 v1 dV c0 t2024-11-21T00:28:53Z i0 u T x-5.5790 y42.5978",
        "n4880580289 v1 dV c0 t2024-11-21T00:28:53Z i0 u T x-5.5800 y42.5990",
        "r13128211 v2 dV c0 t2024-11-21T00:28:53Z i0 u Tenforcement=traffic_signals,type=enforcement "
        "Mn12360445637@from,n4880580289@to,n7936773336@device",
        # Radar de velocidad con el sentido solo en la relación (hacia el este) y su límite
        "n100 v1 dV c0 t2024-01-01T00:00:00Z i0 u Thighway=speed_camera x-3.7000 y40.4000",
        "n101 v1 dV c0 t2024-01-01T00:00:00Z i0 u T x-3.7010 y40.4000",
        "r200 v1 dV c0 t2024-01-01T00:00:00Z i0 u Tenforcement=maxspeed,maxspeed=80,type=enforcement Mn101@from,n100@device",
        # Control de acceso: no es radar
        "n300 v1 dV c0 t2024-01-01T00:00:00Z i0 u Thighway=speed_camera x-3.6000 y40.5000",
        "r301 v1 dV c0 t2024-01-01T00:00:00Z i0 u Tenforcement=access,type=enforcement Mn300@device",
    ]) + "\n"

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "enf.opl").write_text(self.OPL, encoding="utf-8")
        self.rel = leer_enforcement(self.dir / "enf.opl")

    def test_lee_tipo_sentido_y_limite(self):
        self.assertEqual(self.rel["7936773336"]["tipos"], {"traffic_signals"})
        self.assertAlmostEqual(self.rel["7936773336"]["rumbo"], 326, delta=10)
        self.assertEqual(self.rel["100"]["maxspeed"], 80)
        self.assertAlmostEqual(self.rel["100"]["rumbo"], 90, delta=2)

    def test_clase(self):
        self.assertEqual(clase_camara({}, self.rel["7936773336"]), "semaforo")
        self.assertEqual(clase_camara({}, self.rel["300"]), "otro")
        self.assertEqual(clase_camara({}, None), "velocidad")
        self.assertEqual(clase_camara({"enforcement": "red_light_camera"}, None), "semaforo")
        # Si controla velocidad y semáforo, es radar de velocidad
        self.assertEqual(clase_camara({"enforcement": "traffic_signals"}, self.rel["100"]), "velocidad")

    def test_semaforos_aparte_y_sentido_de_la_relacion(self):
        camaras = secuencia([
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-5.5794111, 42.5982876]},
             "properties": {"@id": 7936773336, "highway": "speed_camera", "maxspeed": "50", "direction": "325"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-3.7, 40.4]},
             "properties": {"@id": 100, "highway": "speed_camera", "direction": "270"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-3.6, 40.5]},
             "properties": {"@id": 300, "highway": "speed_camera"}},
        ])
        osm, semaforos, _ = radares_osm(camaras, [], [], self.rel)
        self.assertEqual([r["properties"]["id"] for r in osm], ["osm:100"])
        self.assertEqual([r["properties"]["id"] for r in semaforos], ["osm:7936773336"])
        self.assertEqual(semaforos[0]["properties"]["tipo"], "semaforo")
        self.assertIsNone(semaforos[0]["properties"]["limite"])
        # La relación manda sobre direction (270) y da el límite que no trae el nodo
        self.assertAlmostEqual(osm[0]["properties"]["direccion_osm"], 90, delta=2)
        self.assertEqual(osm[0]["properties"]["limite"], 80)


if __name__ == "__main__":
    unittest.main()
