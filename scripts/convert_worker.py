import json
import os
import shutil
import zipfile
import UnityPy
from UnityPy.enums import TextureFormat

INPUT_PATH = os.environ["INPUT_PATH"]
TARGET_PLATFORM = os.environ.get("TARGET_PLATFORM", "iOS")
SHADOWS_MODE = os.environ.get("SHADOWS_MODE", "keep")
SHADER_REMAP_RAW = os.environ.get("SHADER_REMAP", "{}")
ASTC_BLOCK_SIZE = os.environ.get("ASTC_BLOCK_SIZE", "6x6")

OUT_DIR = "temp_out"
WORK_DIR = "work_tmp"
EXTRACT_DIR = "extracted_in"

os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(WORK_DIR, exist_ok=True)


def parse_shader_remap(raw_str: str) -> dict:
    if not raw_str:
        return {}
    try:
        parsed = json.loads(raw_str)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def get_astc_format(block_size: str, has_alpha: bool) -> TextureFormat:
    if block_size == "8x8":
        return TextureFormat.ASTC_RGBA_8x8 if has_alpha else TextureFormat.ASTC_RGB_8x8
    return TextureFormat.ASTC_RGBA_6x6 if has_alpha else TextureFormat.ASTC_RGB_6x6


def has_image_alpha(img) -> bool:
    if img.mode in ("RGBA", "LA"):
        alpha = img.getchannel("A")
        min_a, _ = alpha.getextrema()
        return min_a < 255
    return False


def process_bundle(src_path: str, dst_path: str, remap_map: dict) -> dict:
    env = UnityPy.load(src_path)
    converted_textures = 0
    skipped_textures = 0
    shader_matches = 0

    for obj in env.objects:
        if obj.type.name == "Texture2D":
            try:
                data = obj.read()
                if getattr(data, "m_Width", 0) <= 0 or getattr(data, "m_Height", 0) <= 0:
                    skipped_textures += 1
                    continue
                img = data.image
                alpha_used = has_image_alpha(img)
                astc_fmt = get_astc_format(ASTC_BLOCK_SIZE, alpha_used)
                data.set_image(img=img, target_format=astc_fmt)
                data.save()
                converted_textures += 1
            except Exception as err:
                print(f"Skip texture in {os.path.basename(src_path)}: {err}")
                skipped_textures += 1

        elif obj.type.name == "Material" and remap_map:
            try:
                data = obj.read()
                shader_ptr = getattr(data, "m_Shader", None)
                shader_name = ""
                if shader_ptr is not None:
                    shader_obj = getattr(shader_ptr, "obj", None)
                    if shader_obj is not None:
                        shader_name = getattr(shader_obj, "m_Name", "") or ""
                if shader_name in remap_map:
                    shader_matches += 1
            except Exception:
                pass

    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    with open(dst_path, "wb") as f:
        f.write(env.file.save())

    return {
        "bundle": os.path.basename(dst_path),
        "target_platform": TARGET_PLATFORM,
        "shadows": SHADOWS_MODE,
        "astc_block_size": ASTC_BLOCK_SIZE,
        "converted_textures": converted_textures,
        "skipped_textures": skipped_textures,
        "shader_matches": shader_matches,
    }


def main():
    if not os.path.exists(INPUT_PATH):
        raise FileNotFoundError(f"Input file not found: {INPUT_PATH}")

    remap_map = parse_shader_remap(SHADER_REMAP_RAW)
    filename = os.path.basename(INPUT_PATH)
    base_name, ext = os.path.splitext(filename)
    ext = ext.lower()

    reports = []

    if ext == ".unity3d":
        dst_bundle = os.path.join(WORK_DIR, filename)
        reports.append(process_bundle(INPUT_PATH, dst_bundle, remap_map))

    elif ext == ".zip":
        if os.path.exists(EXTRACT_DIR):
            shutil.rmtree(EXTRACT_DIR, ignore_errors=True)
        os.makedirs(EXTRACT_DIR, exist_ok=True)

        with zipfile.ZipFile(INPUT_PATH, "r") as zf:
            zf.extractall(EXTRACT_DIR)

        for root, _, files in os.walk(EXTRACT_DIR):
            for f_name in files:
                if f_name.lower().endswith(".unity3d"):
                    full_src = os.path.join(root, f_name)
                    rel_dir = os.path.relpath(root, EXTRACT_DIR)
                    dst_bundle = (
                        os.path.join(WORK_DIR, f_name)
                        if rel_dir == "."
                        else os.path.join(WORK_DIR, rel_dir, f_name)
                    )
                    reports.append(process_bundle(full_src, dst_bundle, remap_map))
    else:
        raise ValueError(f"Unsupported file extension: {ext}")

    report_path = os.path.join(WORK_DIR, "conversion_report.json")
    with open(report_path, "w", encoding="utf-8") as rf:
        json.dump(
            {
                "source_file": filename,
                "target_platform": TARGET_PLATFORM,
                "shadows": SHADOWS_MODE,
                "astc_block_size": ASTC_BLOCK_SIZE,
                "shader_remap_rules": remap_map,
                "bundles": reports,
            },
            rf,
            indent=2,
            ensure_ascii=False,
        )

    out_zip_path = os.path.join(OUT_DIR, f"{base_name}_converted.zip")
    with zipfile.ZipFile(out_zip_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for root, _, files in os.walk(WORK_DIR):
            for f_name in files:
                full_p = os.path.join(root, f_name)
                arc_name = os.path.relpath(full_p, WORK_DIR)
                zout.write(full_p, arcname=arc_name)

    print(f"Done. Output ZIP created: {out_zip_path} | Bundles: {len(reports)}")


if __name__ == "__main__":
    main()
