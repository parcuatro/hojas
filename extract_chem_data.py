import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

SPREADSHEET_ID = "1cmbYCNBnELHolNuAQWwsfT4xII5msSNoJD1moTMSHXI"
SHEET_TITLE = "Datos Químicos"
GS_BIN = r"C:\Program Files\gs\gs10.05.1\bin\gswin64c.exe"
MAPEO_CSV = "mapeo.csv"
PDF_DIR = "pdfs"
SPEC_DIR = "especificaciones"
CACHE_FILE = ".chem_cache.json"

HEADERS = [
    "Código",
    "Nombre Fragancia",
    "Tiene HDS",
    "Tiene Especif.",
    "Densidad HDS 20°C (kg/m³)",
    "Densidad Relativa HDS (20°C)",
    "Densidad Especif. Mín (g/cc)",
    "Densidad Especif. Máx (g/cc)",
    "Índice Refracción Mín (20°C)",
    "Índice Refracción Máx (20°C)",
    "Punto Ebullición (°C)",
    "Presión Vapor 20°C (Pa)",
    "Presión Vapor 50°C (Pa)",
    "Punto Inflamación (°C)",
    "Temp. Ignición Espontánea (°C)",
    "C.O.V. Suministro (% peso)",
    "Conc. C.O.V. 20°C (g/L)",
    "Contiene Etanol",
    "Rango Etanol",
    "Estado Físico",
    "Color (Especif.)",
    "Aroma / Perfil (Especif.)",
    "Vida Útil (Especif.)",
    "Palabra Advertencia",
    "Inflamable (HDS)",
    "Indicaciones Peligro (H-Codes)",
    "Número ONU",
    "Clase Transporte",
    "Componentes Peligrosos (CAS y %)",
    "Emisión HDS",
    "Versión HDS",
]


def extract_pdf_text(pdf_path):
    res = subprocess.run(
        [GS_BIN, "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=txtwrite", "-sOutputFile=-", pdf_path],
        capture_output=True,
    )
    return res.stdout.decode("utf-8", errors="replace")


def clean_val(val):
    if not val:
        return "-"
    v = re.sub(r"\s+", " ", val).strip()
    if "no determinado" in v.lower() or "no aplicable" in v.lower():
        return "-"
    return v


def extract_field(text, pattern):
    m = re.search(pattern, text, re.IGNORECASE)
    return clean_val(m.group(1)) if m else "-"


def parse_hds(pdf_path):
    if not os.path.isfile(pdf_path):
        return {}
    text = extract_pdf_text(pdf_path)

    # Palabra de advertencia (Atención / Peligro) right after DS 57/2019: in 2.2
    adv = "-"
    m_adv = re.search(r"2\.2\s+Elementos de la etiqueta:.*?DS 57/2019:\s*(Atención|Peligro)", text, re.DOTALL | re.IGNORECASE)
    if m_adv:
        adv = m_adv.group(1).capitalize()

    # H-codes in section 2.1 / 2.2
    sec2_m = re.search(r"SECCIÓN 2:.*?SECCIÓN 3:", text, re.DOTALL)
    sec2_text = sec2_m.group(0) if sec2_m else text[:4000]
    h_codes = sorted(set(re.findall(r"\bH\d{3}(?:\+H\d{3})*\b", sec2_text)))
    h_codes_str = ", ".join(h_codes) if h_codes else "-"
    inflamable = "Sí" if any(c.startswith(("H224", "H225", "H226")) for c in h_codes) else "No"

    # Section 3 components
    sec3_m = re.search(r"SECCIÓN 3:.*?SECCIÓN 4:", text, re.DOTALL)
    sec3_text = sec3_m.group(0) if sec3_m else ""
    cas_matches = re.findall(
        r"CAS:\s*([\dA-Za-z-]+(?:\s*\n\s*[\d]+)?)\s+([^\n]+?)\s+(?:Acuático|Irrit\.|Liq\.|Tox\.|Sens\.|Repr\.|Carc\.|Mut\.|Asp\.|STOT|Skin|Eye|Flam).*?([\d.<>\s-]+%)",
        sec3_text,
        re.DOTALL,
    )
    comp_list = []
    has_etanol = "No"
    etanol_range = "-"
    for cas, cname, conc in cas_matches:
        cas_c = re.sub(r"\s+", "", cas)
        cname_c = re.sub(r"\s+", " ", cname).strip()
        conc_c = re.sub(r"\s+", " ", conc).strip()
        if cas_c == "64-17-5" or "etanol" in cname_c.lower():
            has_etanol = "Sí"
            etanol_range = conc_c
        comp_list.append(f"{cname_c} (CAS {cas_c}: {conc_c})")
    if has_etanol == "No" and "64-17-5" in sec3_text:
        has_etanol = "Sí"
    comp_str = "; ".join(comp_list[:8]) if comp_list else ("-" if "No determinado" in sec3_text else "-")

    # Section 8.2 COV
    cov_sum = extract_field(text, r"C\.O\.V\.\s*\(Suministro\):\s*([^\r\n]+)")
    if cov_sum != "-":
        cov_sum = cov_sum.replace("% peso", "").strip()
    cov_conc = "-"
    m_covc = re.search(r"Concentración C\.O\.V\.\s*a\s*20\s*ºC:\s*[\d.,]+\s*kg/m³\s*\(([\d.,]+)\s*g/L\)", text, re.IGNORECASE)
    if m_covc:
        cov_conc = m_covc.group(1).strip()

    # Section 9.1 physical-chemical
    estado = extract_field(text, r"Estado físico a 20\s*ºC:\s*([^\r\n]+)")
    ebullicion = extract_field(text, r"Punto inicial de ebullición:\s*([^\r\n]+)").replace("ºC", "").strip()
    pv20 = extract_field(text, r"Presión de vapor a 20\s*ºC:\s*([^\r\n]+)").replace("Pa", "").strip()
    pv50 = "-"
    m_pv50 = re.search(r"Presión de vapor a 50\s*ºC:\s*([\d.,]+)\s*Pa", text, re.IGNORECASE)
    if m_pv50:
        pv50 = m_pv50.group(1).strip()
    dens_hds = extract_field(text, r"Densidad a 20\s*ºC:\s*([^\r\n]+)").replace("kg/m³", "").strip()
    dens_rel = extract_field(text, r"Densidad relativa a 20\s*ºC:\s*([^\r\n]+)")
    flash = extract_field(text, r"Punto de inflamación:\s*([^\r\n]+)").replace("ºC", "").strip()
    ignicion = extract_field(text, r"Temperatura de ignición espontánea:\s*([^\r\n]+)").replace("ºC", "").strip()

    # Section 14 transport
    onu = extract_field(text, r"14\.1\s+Número NU:\s*([^\r\n]+)")
    if onu == "-" and "no regulado" in text.lower():
        onu = "No regulado"
    clase = "-"
    m_cls = re.search(r"14\.3\s+Clase\(s\) de peligro para el\s+transporte:\s*([^\r\n]+)", text, re.IGNORECASE)
    if m_cls:
        clase = clean_val(m_cls.group(1))
    else:
        m_cls2 = re.search(r"14\.3\s+Clase\(s\) de peligro[^\n]*\n\s*([^\r\n]+)", text, re.IGNORECASE)
        if m_cls2:
            clase = clean_val(m_cls2.group(1))

    # Footer metadata
    emision = extract_field(text, r"Emisión:\s*(\d{2}-\d{2}-\d{4})")
    version = extract_field(text, r"Versión:\s*(\d+)")

    return {
        "dens_hds": dens_hds,
        "dens_rel": dens_rel,
        "ebullicion": ebullicion,
        "pv20": pv20,
        "pv50": pv50,
        "flash": flash,
        "ignicion": ignicion,
        "cov_sum": cov_sum,
        "cov_conc": cov_conc,
        "has_etanol": has_etanol,
        "etanol_range": etanol_range,
        "estado": estado,
        "adv": adv,
        "inflamable": inflamable,
        "h_codes": h_codes_str,
        "onu": onu,
        "clase": clase,
        "componentes": comp_str,
        "emision": emision,
        "version": version,
    }


def parse_spec(pdf_path):
    if not os.path.isfile(pdf_path):
        return {}
    text = extract_pdf_text(pdf_path)

    dens_min, dens_max = "-", "-"
    m_d = re.search(r"Densidad\s*\([^\)]+\)\s+([\d,]+)\s+([\d,]+)", text)
    if m_d:
        dens_min, dens_max = m_d.group(1).strip(), m_d.group(2).strip()

    ir_min, ir_max = "-", "-"
    m_ir = re.search(r"Indice refraccion\s*\([^\)]+\)\s+([\d,]+)\s+([\d,]+)", text, re.IGNORECASE)
    if m_ir:
        ir_min, ir_max = m_ir.group(1).strip(), m_ir.group(2).strip()

    color = extract_field(text, r"Color\s*:\s*([^\r\n]+)")
    aroma = extract_field(text, r"Aroma y sabor\s*:\s*([^\r\n]+)")
    vida = extract_field(text, r"Vida útil\s*:\s*([^\r\n]+)")

    return {
        "dens_min": dens_min,
        "dens_max": dens_max,
        "ir_min": ir_min,
        "ir_max": ir_max,
        "color": color,
        "aroma": aroma,
        "vida": vida,
    }


def process_fragrance(entry):
    codigo, nombre, hds_path, spec_path = entry
    hds = parse_hds(hds_path) if hds_path else {}
    spec = parse_spec(spec_path) if spec_path else {}

    return {
        "codigo": codigo,
        "hds_mtime": os.path.getmtime(hds_path) if hds_path else 0,
        "spec_mtime": os.path.getmtime(spec_path) if spec_path else 0,
        "row": [
            codigo,
            nombre,
            "Sí" if hds_path else "No",
            "Sí" if spec_path else "No",
            hds.get("dens_hds", "-"),
            hds.get("dens_rel", "-"),
            spec.get("dens_min", "-"),
            spec.get("dens_max", "-"),
            spec.get("ir_min", "-"),
            spec.get("ir_max", "-"),
            hds.get("ebullicion", "-"),
            hds.get("pv20", "-"),
            hds.get("pv50", "-"),
            hds.get("flash", "-"),
            hds.get("ignicion", "-"),
            hds.get("cov_sum", "-"),
            hds.get("cov_conc", "-"),
            hds.get("has_etanol", "-"),
            hds.get("etanol_range", "-"),
            hds.get("estado", "-"),
            spec.get("color", "-"),
            spec.get("aroma", "-"),
            spec.get("vida", "-"),
            hds.get("adv", "-"),
            hds.get("inflamable", "-"),
            hds.get("h_codes", "-"),
            hds.get("onu", "-"),
            hds.get("clase", "-"),
            hds.get("componentes", "-"),
            hds.get("emision", "-"),
            hds.get("version", "-"),
        ],
    }


def rgb(hex_str):
    h = hex_str.lstrip("#")
    return {
        "red": int(h[0:2], 16) / 255.0,
        "green": int(h[2:4], 16) / 255.0,
        "blue": int(h[4:6], 16) / 255.0,
    }


def make_cell(val, bold=False, bg=None, fg=None, align=None, size=10):
    cell = {"userEnteredValue": {"stringValue": str(val)}}
    fmt = {"textFormat": {"bold": bold, "fontSize": size}}
    if fg:
        fmt["textFormat"]["foregroundColor"] = rgb(fg)
    if bg:
        fmt["backgroundColor"] = rgb(bg)
    if align:
        fmt["horizontalAlignment"] = align
    cell["userEnteredFormat"] = fmt
    return cell


def sync_to_gsheet(all_rows):
    row_objs = [{"values": [make_cell(h, bold=True, bg="#312E81", fg="#FFFFFF", size=10) for h in HEADERS]}]
    for r in all_rows:
        vals = []
        for idx, c in enumerate(r):
            if idx == 24:  # Inflamable
                if c == "Sí":
                    vals.append(make_cell(c, bold=True, bg="#FEE2E2", fg="#991B1B", align="CENTER"))
                else:
                    vals.append(make_cell(c, align="CENTER"))
            elif idx in (2, 3, 17):
                vals.append(make_cell(c, align="CENTER"))
            else:
                vals.append(make_cell(c))
        row_objs.append({"values": vals})

    requests = [
        {
            "updateSheetProperties": {
                "properties": {
                    "sheetId": 0,
                    "title": SHEET_TITLE,
                    "gridProperties": {"frozenRowCount": 1, "frozenColumnCount": 2, "rowCount": max(400, len(row_objs) + 20), "columnCount": len(HEADERS)},
                },
                "fields": "title,gridProperties.frozenRowCount,gridProperties.frozenColumnCount,gridProperties.rowCount,gridProperties.columnCount",
            }
        },
        {"updateCells": {"range": {"sheetId": 0}, "fields": "userEnteredValue,userEnteredFormat"}},
        {"updateCells": {"start": {"sheetId": 0, "rowIndex": 0, "columnIndex": 0}, "rows": row_objs, "fields": "userEnteredValue,userEnteredFormat"}},
        {"autoResizeDimensions": {"dimensions": {"sheetId": 0, "dimension": "COLUMNS", "startIndex": 0, "endIndex": len(HEADERS)}}},
    ]

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
        json.dump({"requests": requests}, tf, ensure_ascii=False)
        tmp_path = tf.name

    try:
        gsheets_bin = shutil.which("gsheets") or "gsheets"
        res = subprocess.run([gsheets_bin, "mutate", "raw-batch", SPREADSHEET_ID, "-f", tmp_path], capture_output=True, text=True)
        if res.returncode != 0:
            print("Error syncing to Google Sheets:", res.stderr or res.stdout)
            return False
        print(res.stdout.strip())
        return True
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def main():
    parser = argparse.ArgumentParser(description="Extract chemical & physical properties from HDS and Spec PDFs incrementally.")
    parser.add_argument("--force", action="store_true", help="Re-parse all PDFs ignoring local cache.")
    args = parser.parse_args()

    cache = {}
    if not args.force and os.path.isfile(CACHE_FILE):
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            cache = json.load(f)

    entries = []
    with open(MAPEO_CSV, "r", encoding="utf-8-sig") as f:
        for r in csv.reader(f, delimiter=";"):
            if len(r) >= 2:
                codigo = r[0].strip()
                nombre = r[1].strip()
                hds_p = os.path.join(PDF_DIR, f"{codigo}.pdf")
                spec_p = os.path.join(SPEC_DIR, f"{codigo}.pdf")
                entries.append((
                    codigo,
                    nombre,
                    hds_p if os.path.isfile(hds_p) else None,
                    spec_p if os.path.isfile(spec_p) else None,
                ))

    to_process = []
    for codigo, nombre, hds_p, spec_p in entries:
        hds_m = os.path.getmtime(hds_p) if hds_p else 0
        spec_m = os.path.getmtime(spec_p) if spec_p else 0
        cached = cache.get(codigo)
        if not cached or cached.get("hds_mtime") != hds_m or cached.get("spec_mtime") != spec_m or cached.get("row", [None, None])[1] != nombre:
            to_process.append((codigo, nombre, hds_p, spec_p))

    print(f"Total fragrances in mapeo.csv: {len(entries)}")
    print(f"Cached (unchanged): {len(entries) - len(to_process)}")
    print(f"New or updated to parse: {len(to_process)}")

    if not to_process:
        print("Everything is up to date. Nothing to extract or sync.")
        return

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(process_fragrance, to_process))

    for res in results:
        cache[res["codigo"]] = res

    # Keep only active codes in mapeo.csv, sorted by name
    valid_codes = {e[0] for e in entries}
    cache = {k: v for k, v in cache.items() if k in valid_codes}
    all_rows = [cache[e[0]]["row"] for e in entries if e[0] in cache]

    print(f"Syncing {len(all_rows)} rows to Google Sheet {SPREADSHEET_ID}...")
    if sync_to_gsheet(all_rows):
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
        print(f"Saved cache to {CACHE_FILE}.")


if __name__ == "__main__":
    main()
