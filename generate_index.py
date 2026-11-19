import csv
import json
import os


def load_existing_meta(json_file):
    if not os.path.isfile(json_file):
        return {}
    try:
        with open(json_file, mode="r", encoding="utf-8") as f:
            items = json.load(f)
        return {
            it["codigo"]: {
                k: v for k, v in it.items() if k in ("densidad", "vida_util") and v
            }
            for it in items
            if "codigo" in it
        }
    except Exception:
        return {}


def main():
    csv_file = "mapeo.csv"
    hds_json_file = "indice.json"
    spec_json_file = "especificaciones.json"

    existing_spec_meta = load_existing_meta(spec_json_file)

    hds_data = []
    spec_data = []

    with open(csv_file, mode="r", encoding="utf-8-sig") as f:
        # The CSV is separated by semicolons and has no headers
        reader = csv.reader(f, delimiter=";")
        for row in reader:
            if not row or len(row) < 2:
                continue
            codigo = row[0].strip()
            nombre = row[1].strip()

            hds_archivo = f"pdfs/{codigo}.pdf"
            if os.path.isfile(hds_archivo):
                hds_data.append(
                    {
                        "codigo": codigo,
                        "nombre": nombre,
                        "archivo": hds_archivo,
                    }
                )
            else:
                print(f"Warning: {hds_archivo} not found for '{nombre}' ({codigo}), skipping HDS.")

            spec_archivo = f"especificaciones/{codigo}.pdf"
            if os.path.isfile(spec_archivo):
                spec_item = {
                    "codigo": codigo,
                    "nombre": nombre,
                    "archivo": spec_archivo,
                }
                meta = existing_spec_meta.get(codigo)
                if meta:
                    spec_item.update(meta)
                spec_data.append(spec_item)

    with open(hds_json_file, mode="w", encoding="utf-8") as f:
        json.dump(hds_data, f, ensure_ascii=False, indent=4)

    with open(spec_json_file, mode="w", encoding="utf-8") as f:
        json.dump(spec_data, f, ensure_ascii=False, indent=4)

    print(f"Successfully generated {hds_json_file} with {len(hds_data)} entries.")
    print(f"Successfully generated {spec_json_file} with {len(spec_data)} entries.")


if __name__ == "__main__":
    main()
