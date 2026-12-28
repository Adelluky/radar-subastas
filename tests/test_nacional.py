"""Prueba la web y la API juntas sin acceder al BOE ni al Catastro."""
import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from boe_client import Subasta


def fichas(provincia, limite, localidad):
    if provincia == "02":
        raise RuntimeError("BOE simulado")
    if provincia in ("01", "28"):
        return [Subasta("SUB-TEST"), Subasta("SUB-CARA", valor_subasta=150000, provincia="Madrid")]
    return []


class Nacional(unittest.TestCase):
    @patch.object(api, "BoeClient")
    def test_panel(self, cliente):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Instala Playwright y Chromium para probar el panel")
        buscar = cliente.return_value.__enter__.return_value.buscar_con_detalle
        buscar.side_effect = fichas
        with TestClient(api.app) as web, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("RADAR_CHROMIUM"))
            page = browser.new_page()
            page.set_default_timeout(5000)

            def servir(route):
                url = route.request.url
                if not url.startswith("http://testserver/"):
                    return route.abort()
                r = web.get(url)
                route.fulfill(status=r.status_code, body=r.content,
                              content_type=r.headers.get("content-type"))

            page.route("**/*", servir)
            # Acelera solo las pausas entre provincias.
            page.add_init_script("""const esperar = window.setTimeout.bind(window);
                window.setTimeout = (fn, ms) => esperar(fn, ms === 1200 ? 10 : ms);""")
            page.goto("http://testserver/")
            page.locator("#selector-consultas > summary").click()
            tab = page.get_by_role("button", name="Oportunidades", exact=True)
            page.locator("#operations").wait_for()
            if not tab.is_visible():
                page.locator("#operations summary").filter(has_text="Buscar subastas").click()
            tab.click()
            panel = page.locator("#operation-panel")
            provincia = panel.locator('[name=provincia]')
            provincia.select_option("todas")
            for key, value in dict(precio_max="99999.99", entrada_max="40000",
                                   riesgo_max="75", limite="20", localidad="").items():
                panel.locator(f'[name={key}]').fill(value)
            for key in ("incluir_cerradas", "solo_analizables"):
                panel.locator(f'[name={key}]').select_option("false")
            ejecutar = panel.get_by_text("Ejecutar consulta", exact=True)
            ejecutar.click()
            panel.get_by_text("Consulta finalizada", exact=False).wait_for()
            grupos = json.loads(panel.locator("pre").last.text_content())
            self.assertEqual([g["provincia"] for g in grupos], [f"{i:02}" for i in range(1, 53)])
            self.assertEqual(grupos[1]["error"], "HTTP 502")
            self.assertEqual(grupos[2]["total"], 0)
            self.assertEqual(grupos[0]["total"], 1)
            self.assertIsNone(grupos[0]["oportunidades"][0]["valor_subasta"])
            self.assertEqual(grupos[0]["filtros"], dict(precio_max=99999.99, entrada_max=40000,
                             riesgo_max=75, incluir_cerradas=False, solo_analizables=False))
            self.assertEqual(buscar.call_count, 52)
            buscar.assert_called_with("52", 20, None)
            ejecutar.click()
            panel.get_by_text("Detener búsqueda").click()
            panel.get_by_text("Consulta detenida", exact=False).wait_for()
            self.assertLess(buscar.call_count, 104)
            provincia.select_option("28")
            ejecutar.click()
            panel.get_by_text("Consulta completada.").wait_for()
            buscar.assert_called_with("28", 20, None)
            browser.close()
