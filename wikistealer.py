import json
import csv
from pathlib import Path
import shutil
import argparse


def find_file(prefix: str) -> Path:
    """Find the first JSON file in the current directory that starts with prefix."""
    matches = sorted(Path(".").glob(f"{prefix}*.json"))
    if not matches:
        raise FileNotFoundError(f"No file found starting with {prefix}")
    return matches[0]


# ================================
# Configure your paths here
# ================================
CATEGORIES = [
    ("Wearables",
     find_file("PlayerWearables Shared Data"),
     find_file("PlayerWearables_en")),
    ("Consumables",
     find_file("Consumables Shared Data"),
     find_file("Consumables_en")),
    ("World objects",
     find_file("WorldObjects Shared Data"),
     find_file("WorldObjects_en")),
]

RARITY_FILE = find_file("RarityData")
NCB_FILE = find_file("NotComingBackData")
UNIQUE_FILE = find_file("UniqueItemData")
RECYCLE_FILE = find_file("RecyclingData")
TRADE_FILE = find_file("TradeData")

OUT_CSV = Path("items.csv")
OUT_LUA = Path("item_data.lua")

# Map rarity numbers to names
RARITY_NAMES = {1: "Uncommon", 2: "Rare", 3: "Epic", 4: "Legendary"}
PREFIX_ALIASES = {"NAME": "Name", "INFO": "Description"}

SLOT_MAP = {
    "Hat": "Hat",
    "Hair": "Hair",
    "Eyes": "Eyes",
    "Ears": "Ears",
    "FacePaint": "Face paint",
    "FaceHigh": "Face high",
    "FaceLow": "Face low",
    "UpperBodyOver": "Upper body over",
    "UpperBodyUnder": "Upper body under",
    "LowerBodyOver": "Lower body over",
    "LowerBodyUnder": "Lower body under",
    "BackHigh": "Back high",
    "BackLow": "Back low",
    "Shoes": "Shoes",
    "Gloves": "Gloves",
    "HandheldPrimary": "Handheld primary",
}



def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def extract_shared_map(shared_json):
    entries = shared_json.get("m_Entries", {}).get("Array", [])
    return {e.get("m_Id"): e.get("m_Key") for e in entries if e.get("m_Id")}


def extract_localized_map(localized_json):
    entries = localized_json.get("m_TableData", {}).get("Array", [])
    return {e.get("m_Id"): e.get("m_Localized", "") for e in entries if e.get("m_Id")}


def split_key(m_key: str):
    if "_" in m_key:
        prefix, iid = m_key.split("_", 1)
    else:
        prefix, iid = "", m_key
    return prefix, iid


def extract_rarity_map(rarity_json):
    rarity_map = {}
    for entry in rarity_json.get("rarities", {}).get("Array", []):
        rarity_num = entry.get("rarity")
        ids = entry.get("ids", {}).get("Array", [])
        for iid in ids:
            rarity_map[iid] = RARITY_NAMES.get(rarity_num, str(rarity_num))
    return rarity_map


def extract_set(json_obj, key):
    return set(json_obj.get(key, {}).get("Array", []))


def process_category(category, shared_file, localized_file, rarity_map, ncb_set, unique_set, not_recyclable_set, tradeable_set):
    shared_json = load_json(shared_file)
    localized_json = load_json(localized_file)

    id_to_key = extract_shared_map(shared_json)
    id_to_text = extract_localized_map(localized_json)

    rows = []
    for m_id, m_key in id_to_key.items():
        text = id_to_text.get(m_id, "")
        prefix, iid = split_key(m_key)
        rows.append({
            "m_Id": m_id,
            "Key": m_key,
            "Prefix": prefix,
            "ID": iid,
            "LocalizedText": text,
        })

    by_iid = []
    seen = set()
    for r in rows:
        iid = r["ID"]
        if iid not in seen:
            seen.add(iid)
            entry = {"Category": category, "ID": iid}
            by_iid.append(entry)
        entry = next(b for b in by_iid if b["ID"] == iid)
        col = PREFIX_ALIASES.get(r["Prefix"], r["Prefix"] or "Text")
        if r["LocalizedText"]:
            entry[col] = r["LocalizedText"]

    for entry in by_iid:
        iid = entry["ID"]
        entry["Rarity"] = rarity_map.get(iid, "Common")
        entry["NCB"] = "Yes" if iid in ncb_set else "No"
        entry["Unique"] = "Yes" if iid in unique_set else "No"
        entry["Recyclable"] = "No" if iid in not_recyclable_set else "Yes"
        entry["Tradeable"] = "Yes" if iid in tradeable_set else "No"

        if category == "Wearables":
            prefix = iid.split("_", 1)[0]
            entry["Slot"] = SLOT_MAP.get(prefix, "")
        else:
            entry["Slot"] = ""


    return by_iid


def build_sprite_map(sprite_root: Path):
    """Map ID to full sprite path, based on '<ID>_UISprite.png' convention."""
    sprite_map = {}
    for path in sprite_root.rglob("*.png"):
        if path.stem.endswith("_UISprite"):
            iid = path.stem.replace("_UISprite", "")
            sprite_map[iid] = path
    return sprite_map


def attach_sprites(all_rows, sprite_map: dict, out_dir: Path):
    out_dir.mkdir(exist_ok=True)
    for row in all_rows:
        iid = row["ID"]
        name = row.get("Name")
        if not iid or not name:
            row["SpriteFile"] = ""
            continue
        if iid in sprite_map:
            sprite_path = sprite_map[iid]
            out_name = name.replace(" ", "_") + ".png"
            out_path = out_dir / out_name
            shutil.copyfile(sprite_path, out_path)
            row["SpriteFile"] = str(out_path)
        else:
            row["SpriteFile"] = ""


def export_to_lua(all_rows, path: Path):
    seen_names = set()
    with path.open("w", encoding="utf-8") as f:
        f.write("-- Generated automatically. Please do not edit this file manually.\nreturn {\n")
        for row in all_rows:
            name = row.get("Name", "")
            while name in seen_names:
                print(f"Warning: duplicate item name key: '{name}'.")
                name = "KEYDUPE_" + name
            seen_names.add(name)
            f.write(f'  ["{name}"] = {{\n')
            for key, value in row.items():
                if key == "Name":
                    continue
                if isinstance(value, str):
                    if value == "":
                        f.write(f'    {key} = nil,\n')
                        continue
                    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
                    f.write(f'    {key} = "{escaped}",\n')
                elif isinstance(value, bool):
                    f.write(f'    {key} = {"true" if value else "false"},\n')
                else:
                    f.write(f'    {key} = {value},\n')
            f.write("  },\n")
        f.write("}\n")


def main():
    rarity_json = load_json(RARITY_FILE)
    ncb_json = load_json(NCB_FILE)
    unique_json = load_json(UNIQUE_FILE)
    recycle_json = load_json(RECYCLE_FILE)
    trade_json = load_json(TRADE_FILE)

    rarity_map = extract_rarity_map(rarity_json)
    ncb_set = extract_set(ncb_json, "notComingBackItems")
    unique_set = extract_set(unique_json, "uniqueItems")
    not_recyclable_set = extract_set(recycle_json, "notRecyclableItemIds")
    tradeable_set = extract_set(trade_json, "tradeableItemIds")

    all_rows = []
    for category, shared_file, localized_file in CATEGORIES:
        all_rows.extend(process_category(category, shared_file, localized_file, rarity_map, ncb_set, unique_set, not_recyclable_set, tradeable_set))

    parser = argparse.ArgumentParser()
    parser.add_argument("--sprites", type=Path, help="Path to UISprites root folder")
    args = parser.parse_args()

    sprite_map = build_sprite_map(args.sprites) if args.sprites else {}
    out_sprite_dir = Path("ExportedSprites")

    # after building all_rows:
    if sprite_map:
        attach_sprites(all_rows, sprite_map, out_sprite_dir)


    # Sort by category, preserve input order within each category
    category_order = [c[0] for c in CATEGORIES]
    all_rows.sort(key=lambda r: category_order.index(r["Category"]))

    dynamic_cols = set()
    for d in all_rows:
        dynamic_cols.update([k for k in d.keys() if k not in ["Category", "ID"]])

    ordered_cols = ["Category", "ID", "Name", "Description", "Rarity", "Slot", "NCB", "Unique", "Recyclable", "Tradeable"] + \
                   [c for c in list(dynamic_cols) if c not in ["Name", "Description", "Rarity", "Slot", "NCB", "Unique", "Recyclable", "Tradeable"]]

    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=ordered_cols)
        writer.writeheader()
        for d in all_rows:
            row = {c: d.get(c, "") for c in ordered_cols}
            writer.writerow(row)

    print(f"✅ Wrote: {OUT_CSV}")

    export_to_lua(all_rows, OUT_LUA)
    print(f"✅ Wrote: {OUT_LUA}")


if __name__ == "__main__":
    main()
