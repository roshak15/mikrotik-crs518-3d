#!/usr/bin/env python3
"""
Blender 4.5 LTS CAD Builder for MikroTik CRS518-16XS-2XQ-RM (1U Enterprise Switch).
Executes headless on the Google Colab A100 GPU Worker via colab_pipeline.py.

Placeholders injected by colab_pipeline.py:
  __TARGET_MODE__       : "assembled" | "exploded"
  __FOR_GLB_EXPORT__    : True | False
  __EMBEDDED_TEXTURES__ : dict[str, str]  (filename -> base64 PNG)
  __EMBEDDED_SPEC__     : dict            (docs/spec.json)
"""

import base64
import math
import os
from pathlib import Path

import bpy
import bmesh
from mathutils import Vector, Matrix, Euler

TARGET_MODE = __TARGET_MODE__
FOR_GLB_EXPORT = __FOR_GLB_EXPORT__
EMBEDDED_TEXTURES = __EMBEDDED_TEXTURES__
EMBEDDED_SPEC = __EMBEDDED_SPEC__

TEX_DIR = Path("/tmp/crs518_textures")
MASTER_BLEND_PATH = Path("/content/crs518_build/crs518_master.blend")
MM = 0.001  # millimeters -> meters


# ---------------------------------------------------------------------------
# 1. Texture Unpacking & Blender 4.5 LTS PBR Material Factory
# ---------------------------------------------------------------------------

def unpack_textures() -> dict[str, bpy.types.Image]:
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    images: dict[str, bpy.types.Image] = {}
    for fname, b64 in EMBEDDED_TEXTURES.items():
        p = TEX_DIR / fname
        p.write_bytes(base64.b64decode(b64))
        img = bpy.data.images.load(str(p), check_existing=True)
        img.name = fname
        if "normal" in fname.lower():
            img.colorspace_settings.name = "Non-Color"
        else:
            img.colorspace_settings.name = "sRGB"
        images[fname] = img
    return images


def hex_to_rgba(hex_str: str) -> tuple[float, float, float, float]:
    h = hex_str.lstrip("#")
    r, g, b = int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0
    # sRGB to linear for Blender Principled BSDF Base Color
    def to_lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return (to_lin(r), to_lin(g), to_lin(b), 1.0)


def make_pbr_material(
    name: str,
    base_color=(0.5, 0.5, 0.5, 1.0),
    metallic: float = 0.0,
    roughness: float = 0.45,
    coat_weight: float = 0.0,
    coat_roughness: float = 0.1,
    emission_color=(0.0, 0.0, 0.0, 1.0),
    emission_strength: float = 0.0,
    albedo_img: bpy.types.Image | None = None,
    normal_img: bpy.types.Image | None = None,
    normal_strength: float = 0.85,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (420, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (80, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    bsdf.inputs["Base Color"].default_value = base_color
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = 1.45
    bsdf.inputs["Alpha"].default_value = 1.0
    bsdf.inputs["Coat Weight"].default_value = coat_weight
    bsdf.inputs["Coat Roughness"].default_value = coat_roughness
    bsdf.inputs["Emission Color"].default_value = emission_color
    bsdf.inputs["Emission Strength"].default_value = emission_strength
    # Hard rule: KHR_materials_transmission is FORBIDDEN
    bsdf.inputs["Transmission Weight"].default_value = 0.0

    if albedo_img is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.location = (-360, 140)
        tex.image = albedo_img
        tex.extension = "CLIP"
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

    if normal_img is not None:
        ntex = nt.nodes.new("ShaderNodeTexImage")
        ntex.location = (-460, -180)
        ntex.image = normal_img
        ntex.extension = "CLIP"
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nmap.location = (-160, -180)
        nmap.inputs["Strength"].default_value = normal_strength
        nt.links.new(ntex.outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def build_materials(imgs: dict[str, bpy.types.Image]) -> dict[str, bpy.types.Material]:
    m: dict[str, bpy.types.Material] = {}
    pal = EMBEDDED_SPEC["materials_palette"]

    # Enclosure & Metal finishes
    m["top_cover_plain"] = make_pbr_material(
        "MT_Chassis_Top_White",
        base_color=hex_to_rgba(pal["chassis_top_cover_hex"]),
        metallic=0.14,
        roughness=0.40,
        coat_weight=0.08,
        coat_roughness=0.28,
    )
    m["top_cover_tex"] = make_pbr_material(
        "MT_Chassis_Top_Textured",
        base_color=(1.0, 1.0, 1.0, 1.0),
        metallic=0.14,
        roughness=0.40,
        coat_weight=0.08,
        coat_roughness=0.28,
        albedo_img=imgs["tex_top_cover_albedo.png"],
    )
    m["front_faceplate"] = make_pbr_material(
        "MT_Front_Faceplate_Tex",
        base_color=(1.0, 1.0, 1.0, 1.0),
        metallic=0.16,
        roughness=0.38,
        coat_weight=0.06,
        coat_roughness=0.25,
        albedo_img=imgs["tex_front_faceplate_albedo.png"],
    )
    m["base_tray"] = make_pbr_material(
        "MT_Chassis_Base_Steel",
        base_color=hex_to_rgba(pal["chassis_base_tray_hex"]),
        metallic=0.72,
        roughness=0.36,
    )
    m["rack_ear"] = make_pbr_material(
        "MT_Rack_Ear_K54",
        base_color=hex_to_rgba(pal["rack_ears_k54_hex"]),
        metallic=0.82,
        roughness=0.32,
    )
    m["stainless"] = make_pbr_material(
        "MT_Stainless_Cage",
        base_color=(0.68, 0.71, 0.75, 1.0),
        metallic=0.92,
        roughness=0.24,
    )
    m["galvanized"] = make_pbr_material(
        "MT_Galvanized_PSU",
        base_color=(0.56, 0.59, 0.63, 1.0),
        metallic=0.86,
        roughness=0.34,
    )
    m["alum_silver"] = make_pbr_material(
        "MT_Aluminum_Heatsink_Silver",
        base_color=hex_to_rgba(pal["heatsink_anodized_silver_hex"]),
        metallic=0.90,
        roughness=0.28,
    )
    m["alum_black"] = make_pbr_material(
        "MT_Aluminum_Heatsink_Black",
        base_color=hex_to_rgba(pal["heatsink_anodized_black_hex"]),
        metallic=0.78,
        roughness=0.34,
    )
    m["dark_cavity"] = make_pbr_material(
        "MT_Dark_Cavity",
        base_color=(0.015, 0.017, 0.020, 1.0),
        metallic=0.10,
        roughness=0.72,
    )
    m["plastic_black"] = make_pbr_material(
        "MT_ABS_Black",
        base_color=(0.032, 0.035, 0.042, 1.0),
        metallic=0.0,
        roughness=0.46,
    )
    m["rubber_foot"] = make_pbr_material(
        "MT_Rubber_Foot",
        base_color=(0.022, 0.024, 0.026, 1.0),
        metallic=0.0,
        roughness=0.82,
    )
    m["brass"] = make_pbr_material(
        "MT_Brass_Hardware",
        base_color=(0.76, 0.58, 0.22, 1.0),
        metallic=0.94,
        roughness=0.24,
    )
    m["gold"] = make_pbr_material(
        "MT_ENIG_Gold",
        base_color=(0.86, 0.68, 0.18, 1.0),
        metallic=0.96,
        roughness=0.18,
    )
    m["screw_steel"] = make_pbr_material(
        "MT_Screw_M3",
        base_color=(0.62, 0.65, 0.69, 1.0),
        metallic=0.94,
        roughness=0.22,
    )
    m["psu_green"] = make_pbr_material(
        "MT_PSU_Latch_Green",
        base_color=hex_to_rgba(pal["psu_latch_green_hex"]),
        metallic=0.0,
        roughness=0.35,
        coat_weight=0.15,
    )
    m["optic_aqua"] = make_pbr_material(
        "MT_Optic_Pulltab_Aqua",
        base_color=hex_to_rgba(pal["optic_qsfp28_pulltab_hex"]),
        metallic=0.0,
        roughness=0.32,
        coat_weight=0.18,
    )
    m["optic_amber"] = make_pbr_material(
        "MT_Optic_Bail_Amber",
        base_color=hex_to_rgba(pal["optic_sfp28_bail_amber_hex"]),
        metallic=0.15,
        roughness=0.32,
    )
    m["light_pipe"] = make_pbr_material(
        "MT_Acrylic_LightPipe_Opaque",
        base_color=(0.76, 0.80, 0.84, 1.0),
        metallic=0.0,
        roughness=0.08,
        coat_weight=0.85,
        coat_roughness=0.05,
    )
    m["thermal_pad"] = make_pbr_material(
        "MT_Thermal_Pad",
        base_color=(0.35, 0.44, 0.56, 1.0),
        metallic=0.0,
        roughness=0.65,
    )
    m["ribbon_gray"] = make_pbr_material(
        "MT_Ribbon_Cable",
        base_color=(0.38, 0.40, 0.44, 1.0),
        metallic=0.0,
        roughness=0.58,
    )
    m["wire_yellow"] = make_pbr_material(
        "MT_Wire_12V_Yellow",
        base_color=(0.82, 0.62, 0.04, 1.0),
        metallic=0.0,
        roughness=0.42,
    )
    m["molex_white"] = make_pbr_material(
        "MT_Molex_Nylon",
        base_color=(0.78, 0.77, 0.72, 1.0),
        metallic=0.0,
        roughness=0.44,
    )
    m["cap_blue"] = make_pbr_material(
        "MT_Polymer_Cap_Stripe",
        base_color=(0.08, 0.22, 0.58, 1.0),
        metallic=0.1,
        roughness=0.32,
    )
    m["telemetry_plate"] = make_pbr_material(
        "MT_Status_Telemetry_Screen",
        base_color=(1.0, 1.0, 1.0, 1.0),
        metallic=0.05,
        roughness=0.14,
        coat_weight=0.75,
        coat_roughness=0.05,
        emission_color=(1.0, 1.0, 1.0, 1.0),
        emission_strength=0.75,
        albedo_img=imgs["tex_telemetry_default.png"],
    )
    # Also connect tex_telemetry_default.png to Emission Color for crisp OLED glow
    tp_nt = m["telemetry_plate"].node_tree
    tp_bsdf = next(n for n in tp_nt.nodes if n.type == "BSDF_PRINCIPLED")
    tp_tex = next(n for n in tp_nt.nodes if n.type == "TEX_IMAGE")
    tp_nt.links.new(tp_tex.outputs["Color"], tp_bsdf.inputs["Emission Color"])

    # Textured Materials (PCB, Ports Interior Atlas, Chips/Labels Atlas)
    m["pcb_plain"] = make_pbr_material(
        "MT_PCB_FR4_Edge",
        base_color=hex_to_rgba(pal["pcb_soldermask_hex"]),
        metallic=0.05,
        roughness=0.36,
        coat_weight=0.15,
    )
    m["pcb_tex"] = make_pbr_material(
        "MT_PCB_Mainboard_Tex",
        base_color=(1.0, 1.0, 1.0, 1.0),
        metallic=0.18,
        roughness=0.34,
        coat_weight=0.18,
        coat_roughness=0.20,
        albedo_img=imgs["tex_pcb_mainboard_albedo.png"],
        normal_img=imgs["tex_pcb_mainboard_normal.png"],
        normal_strength=0.75,
    )
    m["ports_atlas"] = make_pbr_material(
        "MT_Ports_Interior_Atlas",
        base_color=(1.0, 1.0, 1.0, 1.0),
        metallic=0.52,
        roughness=0.32,
        albedo_img=imgs["tex_ports_interior_atlas.png"],
        normal_img=imgs["tex_ports_interior_normal.png"],
        normal_strength=0.9,
    )
    m["chips_labels"] = make_pbr_material(
        "MT_Chips_Labels_Atlas",
        base_color=(1.0, 1.0, 1.0, 1.0),
        metallic=0.06,
        roughness=0.42,
        albedo_img=imgs["tex_chips_labels_albedo.png"],
    )

    # 6 Canonical Animated LED Materials (exact spec names!)
    for led in EMBEDDED_SPEC["animated_led_materials"]:
        rgba = tuple(led["color_rgba"])
        m[led["name"]] = make_pbr_material(
            led["name"],
            base_color=rgba,
            metallic=0.0,
            roughness=0.12,
            coat_weight=0.65,
            coat_roughness=0.05,
            emission_color=rgba,
            emission_strength=float(led["default_emission_strength"]),
        )

    return m


# ---------------------------------------------------------------------------
# 2. Clean BMesh Geometry & UV Helpers (all inputs in millimeters!)
# ---------------------------------------------------------------------------

def create_empty(name: str, parent=None) -> bpy.types.Object:
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_type = "PLAIN_AXES"
    obj.empty_display_size = 0.015
    bpy.context.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def finish_mesh_obj(
    name: str,
    bm: bmesh.types.BMesh,
    mats: list[bpy.types.Material],
    parent=None,
    bevel_mm: float = 0.0,
    bevel_segs: int = 2,
    auto_box_uv: bool = True,
) -> bpy.types.Object:
    # Ensure UV layer exists
    uv_layer = bm.loops.layers.uv.verify()
    if auto_box_uv:
        # Simple clean cubic UV for untextured / default faces that have (0,0) UVs
        for f in bm.faces:
            all_zero = all(l[uv_layer].uv.length < 1e-6 for l in f.loops)
            if all_zero:
                n = f.normal
                ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
                for l in f.loops:
                    co = l.vert.co
                    if az >= ax and az >= ay:
                        l[uv_layer].uv = (co.x * 4.0, co.y * 4.0)
                    elif ay >= ax:
                        l[uv_layer].uv = (co.x * 4.0, co.z * 4.0)
                    else:
                        l[uv_layer].uv = (co.y * 4.0, co.z * 4.0)

    if bevel_mm > 0.0 and len(bm.edges) > 0:
        bmesh.ops.bevel(
            bm,
            geom=list(bm.edges),
            offset=bevel_mm * MM,
            segments=bevel_segs,
            profile=0.5,
            affect="EDGES",
            clamp_overlap=True,
        )

    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))

    # Triangulate >4-vert ngons so MikkTSpace export_tangents=True succeeds 100%
    ngons = [f for f in bm.faces if len(f.verts) > 4]
    if ngons:
        bmesh.ops.triangulate(bm, faces=ngons)

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    for mt in mats:
        mesh.materials.append(mt)

    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def bm_add_box(
    bm: bmesh.types.BMesh,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
    mat_idx: int = 0,
):
    """Add an axis-aligned box given millimeter min/max coordinates."""
    cx = 0.5 * (x0 + x1) * MM
    cy = 0.5 * (y0 + y1) * MM
    cz = 0.5 * (z0 + z1) * MM
    sx = max(0.05, abs(x1 - x0)) * MM
    sy = max(0.05, abs(y1 - y0)) * MM
    sz = max(0.05, abs(z1 - z0)) * MM
    mat = Matrix.Translation((cx, cy, cz)) @ Matrix.Diagonal((sx, sy, sz, 1.0))
    ret = bmesh.ops.create_cube(bm, size=1.0, matrix=mat)
    verts = set(ret["verts"])
    faces = [f for f in bm.faces if all(v in verts for v in f.verts)]
    for f in faces:
        f.material_index = mat_idx
    return faces


def bm_add_cylinder(
    bm: bmesh.types.BMesh,
    cx: float,
    cy: float,
    cz: float,
    radius_mm: float,
    depth_mm: float,
    axis: str = "Z",
    segments: int = 16,
    mat_idx: int = 0,
):
    rot = Matrix.Identity(4)
    if axis == "Y":
        rot = Matrix.Rotation(math.pi / 2.0, 4, "X")
    elif axis == "X":
        rot = Matrix.Rotation(math.pi / 2.0, 4, "Y")
    mat = Matrix.Translation((cx * MM, cy * MM, cz * MM)) @ rot
    ret = bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segments,
        radius1=radius_mm * MM,
        radius2=radius_mm * MM,
        depth=depth_mm * MM,
        matrix=mat,
    )
    verts = set(ret["verts"])
    faces = [f for f in bm.faces if all(v in verts for v in f.verts)]
    for f in faces:
        f.material_index = mat_idx
    return faces


def bm_add_uv_quad(
    bm: bmesh.types.BMesh,
    p0_mm: tuple[float, float, float],
    p1_mm: tuple[float, float, float],
    p2_mm: tuple[float, float, float],
    p3_mm: tuple[float, float, float],
    uv_rect: tuple[float, float, float, float],
    mat_idx: int = 0,
):
    """
    Create a single quad with explicit UV corners:
      p0 -> (u0, v0), p1 -> (u1, v0), p2 -> (u1, v1), p3 -> (u0, v1)
    Vertex order determines face normal (CCW looking at front).
    """
    uv_layer = bm.loops.layers.uv.verify()
    u0, v0, u1, v1 = uv_rect
    vs = [bm.verts.new((p[0] * MM, p[1] * MM, p[2] * MM)) for p in (p0_mm, p1_mm, p2_mm, p3_mm)]
    f = bm.faces.new(vs)
    f.material_index = mat_idx
    uvs = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    for loop, uv in zip(f.loops, uvs):
        loop[uv_layer].uv = uv
    return f


def bm_add_plate_with_cutouts(
    bm: bmesh.types.BMesh,
    x_min: float,
    x_max: float,
    z_min: float,
    z_max: float,
    y_front: float,
    y_back: float,
    cutouts: list[tuple[float, float, float, float]],
    mat_idx: int = 0,
    planar_uv_bounds: tuple[float, float, float, float] | None = None,
):
    """
    Build a manifold extruded 2D plate in the X-Z plane with clean rectangular cutouts
    by decomposing the domain along sorted cutout gridlines — zero booleans, zero ngons!
    """
    xs = sorted(set([x_min, x_max] + [v for c in cutouts for v in (c[0], c[1]) if x_min <= v <= x_max]))
    zs = sorted(set([z_min, z_max] + [v for c in cutouts for v in (c[2], c[3]) if z_min <= v <= z_max]))

    uv_layer = bm.loops.layers.uv.verify()
    for i in range(len(xs) - 1):
        xa, xb = xs[i], xs[i + 1]
        if xb - xa < 0.05:
            continue
        mx = 0.5 * (xa + xb)
        for j in range(len(zs) - 1):
            za, zb = zs[j], zs[j + 1]
            if zb - za < 0.05:
                continue
            mz = 0.5 * (za + zb)
            inside_cut = any(c[0] <= mx <= c[1] and c[2] <= mz <= c[3] for c in cutouts)
            if inside_cut:
                continue
            faces = bm_add_box(bm, xa, xb, y_front, y_back, za, zb, mat_idx=mat_idx)
            if planar_uv_bounds is not None:
                ux0, ux1, uz0, uz1 = planar_uv_bounds
                for f in faces:
                    for l in f.loops:
                        co = l.vert.co
                        u = (co.x / MM - ux0) / (ux1 - ux0)
                        v = (co.z / MM - uz0) / (uz1 - uz0)
                        l[uv_layer].uv = (max(0.0, min(1.0, u)), max(0.0, min(1.0, v)))


# ---------------------------------------------------------------------------
# 3. Build All 13 Canonical Assemblies + 12 Named Child Nodes
# ---------------------------------------------------------------------------

def build_chassis_top_cover(mats: dict) -> bpy.types.Object:
    root = create_empty("Chassis_Top_Cover")

    # Main U-shaped powder-coated white/silver top lid with stepped side skirts
    bm = bmesh.new()
    # Top solid sheet (Z = 42.9..44.5 mm)
    top_faces = bm_add_box(bm, -221.5, 221.5, -131.5, 132.5, 42.9, 44.5, mat_idx=0)
    # Assign crisp top UV mapping to upward-facing lid polygon
    uv_layer = bm.loops.layers.uv.verify()
    for f in top_faces:
        if f.normal.z > 0.8:
            f.material_index = 1  # tex_top_cover_albedo.png
            for l in f.loops:
                x_mm = l.vert.co.x / MM
                y_mm = l.vert.co.y / MM
                u = (x_mm + 221.5) / 443.0
                v = (y_mm + 131.5) / 264.0
                l[uv_layer].uv = (u, v)

    # Wrap-down upper side skirts (Z = 22.0..43.2 mm, outer flush at ±221.5)
    bm_add_box(bm, -221.5, -219.7, -131.5, 132.5, 22.0, 43.2, mat_idx=0)
    bm_add_box(bm, 219.7, 221.5, -131.5, 132.5, 22.0, 43.2, mat_idx=0)
    # Signature MikroTik stepped lower skirt lip meeting darker gray steel base tray (Z = 18.0..22.2)
    bm_add_box(bm, -221.1, -219.7, -131.5, 132.5, 18.0, 22.2, mat_idx=0)
    bm_add_box(bm, 219.7, 221.1, -131.5, 132.5, 18.0, 22.2, mat_idx=0)
    # Rear top return lip (Z = 41.2..43.2)
    bm_add_box(bm, -219.7, 219.7, 130.8, 132.5, 41.2, 43.2, mat_idx=0)
    # Front top lip behind faceplate
    bm_add_box(bm, -219.7, 219.7, -131.5, -129.8, 41.5, 43.2, mat_idx=0)

    # M3 countersunk stainless side & rear screws
    for sx in (-221.6, 221.6):
        for sy in (-60.0, 20.0, 100.0):
            bm_add_cylinder(bm, sx, sy, 26.0, 2.2, 0.8, axis="X", segments=12, mat_idx=2)
    for rx in (-150.0, 150.0):
        bm_add_cylinder(bm, rx, 132.6, 42.3, 2.0, 0.7, axis="Y", segments=12, mat_idx=2)

    finish_mesh_obj(
        "Chassis_Top_Cover_Mesh",
        bm,
        [mats["top_cover_plain"], mats["top_cover_tex"], mats["screw_steel"]],
        parent=root,
        bevel_mm=0.45,
        bevel_segs=2,
    )

    # Child: Status_Telemetry_Plate on front-top-right of lid with exact 512:192 aspect & upright (0,0)-(1,1) UV
    # Chamfered dark anodized bezel + flat OLED screen quad for Three.js runtime CanvasTexture (flipY=false)
    bm_bez = bmesh.new()
    bm_add_box(bm_bez, 106.5, 205.5, -115.5, -76.5, 44.5, 44.82, mat_idx=0)
    bez_obj = finish_mesh_obj(
        "Status_Telemetry_Bezel",
        bm_bez,
        [mats["alum_black"]],
        parent=root,
        bevel_mm=0.35,
        bevel_segs=2,
    )
    bm_tp = bmesh.new()
    # Upright screen quad facing +Z (96.0 x 36.0 mm = exact 512:192 aspect!)
    bm_add_uv_quad(
        bm_tp,
        (108.0, -114.0, 44.88),
        (204.0, -114.0, 44.88),
        (204.0, -78.0, 44.88),
        (108.0, -78.0, 44.88),
        (0.0, 0.0, 1.0, 1.0),
        mat_idx=0,
    )
    finish_mesh_obj(
        "Status_Telemetry_Plate",
        bm_tp,
        [mats["telemetry_plate"]],
        parent=root,
        bevel_mm=0.0,
        auto_box_uv=False,
    )
    return root


def build_front_io_faceplate(mats: dict) -> bpy.types.Object:
    root = create_empty("Front_IO_Faceplate")
    fp = EMBEDDED_SPEC["front_panel_layout"]

    # Collect exact rectangular cutouts (x_world_min, x_world_max, z_min, z_max)
    cutouts: list[tuple[float, float, float, float]] = []
    for q in fp["qsfp28_ports"]:
        x0, x1 = q["x_from_left_mm"]
        z0, z1 = q["z_mm"]
        cutouts.append((x0 - 221.5, x1 - 221.5, z0, z1))

    # SFP28: 2 blocks (block 1 = cols 1..4, block 2 = cols 5..8)
    for col in fp["sfp28_columns"]:
        x0, x1 = col["x_from_left_mm"]
        tz0, tz1 = col["top_z_mm"]
        bz0, bz1 = col["bottom_z_mm"]
        cutouts.append((x0 - 221.5, x1 - 221.5, tz0, tz1))
        cutouts.append((x0 - 221.5, x1 - 221.5, bz0, bz1))

    # Stacked RJ45
    rj = fp["rj45_stacked"]
    rx0, rx1 = rj["x_from_left_mm"]
    ct0, ct1 = rj["console_top"]["z_mm"]
    mb0, mb1 = rj["mgmt_bottom"]["z_mm"]
    cutouts.append((rx0 - 221.5, rx1 - 221.5, ct0, ct1))
    cutouts.append((rx0 - 221.5, rx1 - 221.5, mb0, mb1))

    # Vertical USB-A
    usb = fp["usb_port"]
    ux0, ux1 = usb["x_from_left_mm"]
    uz0, uz1 = usb["z_mm"]
    cutouts.append((ux0 - 221.5, ux1 - 221.5, uz0, uz1))

    # Build clean manifold front bezel with exact planar UV mapping
    bm = bmesh.new()
    bm_add_plate_with_cutouts(
        bm,
        x_min=-221.5,
        x_max=221.5,
        z_min=0.5,
        z_max=44.0,
        y_front=-132.5,
        y_back=-130.0,
        cutouts=cutouts,
        mat_idx=0,
        planar_uv_bounds=(-221.5, 221.5, 0.0, 44.5),
    )

    # Recessed 3D dark louver backing directly behind the upper V/Lambda chevron vent band
    bm_add_box(bm, -212.0, 212.0, -130.0, -128.8, 37.2, 42.8, mat_idx=1)

    # Recessed metallic perimeter trim frames around QSFP28, SFP28 blocks, RJ45, USB
    for c in cutouts:
        cx0, cx1, cz0, cz1 = c
        t = 0.45
        bm_add_box(bm, cx0 - t, cx1 + t, -132.65, -129.8, cz1, cz1 + t, mat_idx=2)
        bm_add_box(bm, cx0 - t, cx1 + t, -132.65, -129.8, cz0 - t, cz0, mat_idx=2)
        bm_add_box(bm, cx0 - t, cx0, -132.65, -129.8, cz0, cz1, mat_idx=2)
        bm_add_box(bm, cx1, cx1 + t, -132.65, -129.8, cz0, cz1, mat_idx=2)

    # Recessed RESET pinhole bezel ring
    rst = fp["reset_pinhole"]
    bm_add_cylinder(bm, rst["center_x_mm"], -132.3, rst["center_z_mm"], 1.35, 1.0, axis="Y", segments=14, mat_idx=1)

    finish_mesh_obj(
        "Front_IO_Faceplate_Panel",
        bm,
        [mats["front_faceplate"], mats["dark_cavity"], mats["stainless"]],
        parent=root,
        bevel_mm=0.0,
        auto_box_uv=False,
    )

    # Physical glowing LED light-pipe lenses (6 canonical animated LED materials!)
    led_mats = [
        mats["MT_LED_PWR1"],      # 0
        mats["MT_LED_PWR2"],      # 1
        mats["MT_LED_FAULT"],     # 2
        mats["MT_LED_USR"],       # 3
        mats["MT_LED_QSFP_Act"],  # 4
        mats["MT_LED_SFP_Act"],   # 5
    ]
    mat_idx_map = {mt.name: i for i, mt in enumerate(led_mats)}
    bm_led = bmesh.new()

    # 4 vertical status LEDs (PWR1, PWR2, FAULT, USR)
    sleds = fp["status_leds"]
    for item in sleds["items"]:
        idx = mat_idx_map[item["material"]]
        bm_add_cylinder(bm_led, sleds["center_x_mm"], -132.65, item["z_mm"], 1.05, 1.6, axis="Y", segments=12, mat_idx=idx)

    # 4 QSFP28 dual LEDs
    for q in fp["qsfp28_ports"]:
        for lx, lz in q["led_positions_mm"]:
            bm_add_cylinder(bm_led, lx, -132.65, lz, 1.05, 1.6, axis="Y", segments=12, mat_idx=4)

    # 16 SFP28 per-port LEDs (aligned with tex_front_faceplate_albedo LED bezels at cx - 5.2 mm)
    for col in fp["sfp28_columns"]:
        lx = col["center_x_mm"] - 5.2
        bm_add_cylinder(bm_led, lx, -132.65, 32.7, 0.72, 1.4, axis="Y", segments=10, mat_idx=5)
        bm_add_cylinder(bm_led, lx, -132.65, 3.6, 0.72, 1.4, axis="Y", segments=10, mat_idx=5)

    finish_mesh_obj(
        "Front_Status_LEDs",
        bm_led,
        led_mats,
        parent=root,
        bevel_mm=0.0,
    )
    return root


def build_rack_ears_k54(mats: dict) -> tuple[bpy.types.Object, bpy.types.Object, bpy.types.Object]:
    root = create_empty("Rack_Ears_K54")

    def make_ear(name: str, side: int) -> bpy.types.Object:
        # side = -1 (Left), +1 (Right)
        bm = bmesh.new()
        x_chassis = side * 221.5
        x_outer = side * 241.3
        xa, xb = (x_outer, x_chassis) if side < 0 else (x_chassis, x_outer)

        # Front 19" flange with 2 EIA-310-D oval/rectangular mounting slots
        slot_x0 = side * 235.5 if side < 0 else 227.5
        slot_x1 = side * 227.5 if side < 0 else 235.5
        ear_cuts = [
            (slot_x0, slot_x1, 7.0, 14.5),
            (slot_x0, slot_x1, 30.0, 37.5),
        ]
        bm_add_plate_with_cutouts(
            bm,
            x_min=xa,
            x_max=xb,
            z_min=1.0,
            z_max=43.5,
            y_front=-132.5,
            y_back=-130.0,
            cutouts=ear_cuts,
            mat_idx=0,
        )

        # Side mounting wing (50 mm deep along chassis side, thickness 2.0 mm)
        sx0, sx1 = (x_chassis - 2.0, x_chassis) if side < 0 else (x_chassis, x_chassis + 2.0)
        bm_add_box(bm, sx0, sx1, -132.5, -82.5, 1.0, 43.5, mat_idx=0)
        # Reinforcing corner gusset ribs
        bm_add_box(bm, sx0, sx1, -130.0, -118.0, 1.0, 4.0, mat_idx=0)
        bm_add_box(bm, sx0, sx1, -130.0, -118.0, 40.5, 43.5, mat_idx=0)

        # 4x M4 mounting screws fastening ear to chassis side
        screw_x = sx0 - 0.5 if side < 0 else sx1 + 0.5
        for sy in (-120.0, -94.0):
            for sz in (11.5, 33.0):
                bm_add_cylinder(bm, screw_x, sy, sz, 2.8, 1.2, axis="X", segments=14, mat_idx=1)

        return finish_mesh_obj(
            name,
            bm,
            [mats["rack_ear"], mats["screw_steel"]],
            parent=root,
            bevel_mm=0.35,
            bevel_segs=1,
        )

    ear_l = make_ear("Rack_Ear_Left", -1)
    ear_r = make_ear("Rack_Ear_Right", +1)
    return root, ear_l, ear_r


def build_pluggable_optics_kit(mats: dict) -> tuple[bpy.types.Object, list[bpy.types.Object]]:
    root = create_empty("Pluggable_Optics_Kit")
    regs = EMBEDDED_SPEC["textures"]["files"]["chips_labels_albedo"]["regions_uv"]
    q2_uv = EMBEDDED_SPEC["textures"]["files"]["ports_interior_atlas"]["quadrants_uv"]["sfp28_interior"]

    children: list[bpy.types.Object] = []

    # 1. Optic_QSFP28_1 (XQ+85MP01D 100G SR4 in qsfp28-1-1, X=-193.4, Z=14.1)
    bm_q = bmesh.new()
    cx, cz = -193.4, 14.1
    # Die-cast metallic shell (18.35 x 64.0 x 8.5 mm, Y = -139.0 .. -75.0)
    bm_add_box(bm_q, cx - 9.15, cx + 9.15, -139.0, -75.0, cz - 4.2, cz + 4.2, mat_idx=0)
    # Rear PCB gold edge tongue
    bm_add_box(bm_q, cx - 7.8, cx + 7.8, -75.0, -72.0, cz - 0.8, cz + 0.8, mat_idx=3)
    # Front MPO-12 optical port face
    bm_add_box(bm_q, cx - 7.6, cx + 7.6, -139.4, -138.8, cz - 3.0, cz + 3.0, mat_idx=4)
    # Signature turquoise/aqua molded pull-tab loop extending forward to Y = -147.0
    bm_add_box(bm_q, cx - 8.2, cx - 6.6, -147.0, -138.5, cz - 3.6, cz - 2.2, mat_idx=1)
    bm_add_box(bm_q, cx + 6.6, cx + 8.2, -147.0, -138.5, cz - 3.6, cz - 2.2, mat_idx=1)
    bm_add_box(bm_q, cx - 8.2, cx + 8.2, -147.0, -144.8, cz - 3.6, cz - 1.8, mat_idx=1)
    # Top UV-mapped XQ+85MP01D label
    u0, v0, u1, v1 = regs["optic_qsfp28_label"]
    bm_add_uv_quad(
        bm_q,
        (cx - 8.2, -134.0, cz + 4.28),
        (cx + 8.2, -134.0, cz + 4.28),
        (cx + 8.2, -92.0, cz + 4.28),
        (cx - 8.2, -92.0, cz + 4.28),
        (u0, v0, u1, v1),
        mat_idx=2,
    )
    o_qsfp = finish_mesh_obj(
        "Optic_QSFP28_1",
        bm_q,
        [mats["stainless"], mats["optic_aqua"], mats["chips_labels"], mats["gold"], mats["dark_cavity"]],
        parent=root,
        bevel_mm=0.25,
        bevel_segs=1,
    )
    children.append(o_qsfp)

    # 2 & 3. Optic_SFP28_1 (sfp28-1, top) and Optic_SFP28_2 (sfp28-2, bottom)
    sfp_specs = [
        ("Optic_SFP28_1", -138.0, 25.45, mats["optic_aqua"]),
        ("Optic_SFP28_2", -138.0, 12.05, mats["optic_amber"]),
    ]
    su0, sv0, su1, sv1 = regs["optic_sfp28_label"]
    for name, scx, scz, bail_mat in sfp_specs:
        bm_s = bmesh.new()
        # Die-cast SFP28 body (13.4 x 51.0 x 8.5 mm, Y = -140.0..-89.0)
        bm_add_box(bm_s, scx - 6.65, scx + 6.65, -140.0, -89.0, scz - 4.15, scz + 4.15, mat_idx=0)
        # Rear PCB connector edge
        bm_add_box(bm_s, scx - 5.4, scx + 5.4, -89.0, -86.5, scz - 0.7, scz + 0.7, mat_idx=3)
        # Front duplex LC optical bore face (lower half of Quad 2 in ports_interior_atlas)
        bm_add_uv_quad(
            bm_s,
            (scx - 5.8, -140.15, scz - 3.3),
            (scx + 5.8, -140.15, scz - 3.3),
            (scx + 5.8, -140.15, scz + 3.3),
            (scx - 5.8, -140.15, scz + 3.3),
            (q2_uv[0] + 0.04, q2_uv[1] + 0.02, q2_uv[2] - 0.04, q2_uv[1] + 0.28),
            mat_idx=4,
        )
        # Color-coded bail clasp latch (extending to Y = -145.5)
        bm_add_box(bm_s, scx - 6.4, scx - 5.2, -145.5, -139.5, scz - 3.5, scz + 2.8, mat_idx=1)
        bm_add_box(bm_s, scx + 5.2, scx + 6.4, -145.5, -139.5, scz - 3.5, scz + 2.8, mat_idx=1)
        bm_add_box(bm_s, scx - 6.4, scx + 6.4, -145.5, -143.8, scz - 3.8, scz - 2.0, mat_idx=1)
        # Top UV-mapped XS+85LC01D label
        bm_add_uv_quad(
            bm_s,
            (scx - 5.8, -133.0, scz + 4.22),
            (scx + 5.8, -133.0, scz + 4.22),
            (scx + 5.8, -98.0, scz + 4.22),
            (scx - 5.8, -98.0, scz + 4.22),
            (su0, sv0, su1, sv1),
            mat_idx=2,
        )
        o_sfp = finish_mesh_obj(
            name,
            bm_s,
            [mats["stainless"], bail_mat, mats["chips_labels"], mats["gold"], mats["ports_atlas"]],
            parent=root,
            bevel_mm=0.22,
            bevel_segs=1,
        )
        children.append(o_sfp)

    return root, children


def build_qsfp28_cages_heatsinks(mats: dict) -> bpy.types.Object:
    root = create_empty("QSFP28_Cages_Heatsinks")
    fp = EMBEDDED_SPEC["front_panel_layout"]
    q1_uv = EMBEDDED_SPEC["textures"]["files"]["ports_interior_atlas"]["quadrants_uv"]["qsfp28_interior"]

    bm = bmesh.new()
    for q in fp["qsfp28_ports"]:
        cx = q["center_x_mm"]
        cz = q["center_z_mm"]
        # Hollow stainless-steel QSFP28 cage (top, bottom, left, right, back walls)
        w2, h2 = 10.2, 5.7
        t = 0.85
        y0, y1 = -129.0, -56.5
        bm_add_box(bm, cx - w2, cx + w2, y0, y1, cz + h2 - t, cz + h2, mat_idx=0)
        bm_add_box(bm, cx - w2, cx + w2, y0, y1, cz - h2, cz - h2 + t, mat_idx=0)
        bm_add_box(bm, cx - w2, cx - w2 + t, y0, y1, cz - h2, cz + h2, mat_idx=0)
        bm_add_box(bm, cx + w2 - t, cx + w2, y0, y1, cz - h2, cz + h2, mat_idx=0)
        bm_add_box(bm, cx - w2, cx + w2, y1 - 1.5, y1, cz - h2, cz + h2, mat_idx=0)

        # Perimeter EMI spring-finger crown along front opening
        for fx in range(-8, 9, 4):
            bm_add_box(bm, cx + fx - 0.9, cx + fx + 0.9, y0 - 0.4, y0 + 2.2, cz + h2, cz + h2 + 0.65, mat_idx=0)
            bm_add_box(bm, cx + fx - 0.9, cx + fx + 0.9, y0 - 0.4, y0 + 2.2, cz - h2 - 0.65, cz - h2, mat_idx=0)

        # UV-mapped QSFP28 internal 38-pin connector face recessed inside cage
        bm_add_uv_quad(
            bm,
            (cx - 9.2, y0 + 14.0, cz - 4.7),
            (cx + 9.2, y0 + 14.0, cz - 4.7),
            (cx + 9.2, y0 + 14.0, cz + 4.7),
            (cx - 9.2, y0 + 14.0, cz + 4.7),
            q1_uv,
            mat_idx=2,
        )

        # Signature CRS518 TALL finned aluminum riding heatsink clamped on top of each QSFP28 cage!
        # Base plate sitting on cage roof (Z = 20.0 .. 22.8 mm)
        bm_add_box(bm, cx - 9.8, cx + 9.8, -118.0, -59.0, 20.0, 22.8, mat_idx=1)
        # 10 longitudinal front-to-back cooling fins rising tall to Z = 39.2 mm!
        num_fins = 10
        for fi in range(num_fins):
            fx = (cx - 9.0) + fi * (18.0 / (num_fins - 1))
            bm_add_box(bm, fx - 0.48, fx + 0.48, -118.0, -59.0, 22.8, 39.2, mat_idx=1)
        # Stainless spring-wire retention clip clamping heatsink onto cage
        for clip_y in (-104.0, -72.0):
            bm_add_box(bm, cx - 10.6, cx + 10.6, clip_y - 1.2, clip_y + 1.2, 22.2, 23.4, mat_idx=0)
            bm_add_box(bm, cx - 10.6, cx - 10.0, clip_y - 1.2, clip_y + 1.2, 11.0, 23.4, mat_idx=0)
            bm_add_box(bm, cx + 10.0, cx + 10.6, clip_y - 1.2, clip_y + 1.2, 11.0, 23.4, mat_idx=0)

    finish_mesh_obj(
        "QSFP28_Cages_Heatsinks_Mesh",
        bm,
        [mats["stainless"], mats["alum_silver"], mats["ports_atlas"]],
        parent=root,
        bevel_mm=0.20,
        bevel_segs=1,
    )
    return root


def build_sfp28_stacked_cages(mats: dict) -> bpy.types.Object:
    root = create_empty("SFP28_Stacked_Cages_16x")
    fp = EMBEDDED_SPEC["front_panel_layout"]
    q2_uv = EMBEDDED_SPEC["textures"]["files"]["ports_interior_atlas"]["quadrants_uv"]["sfp28_interior"]
    bm = bmesh.new()

    y0, y1 = -129.0, -74.5
    # Two 2x4 ganged cage blocks (Block 1: cols 0..3, Block 2: cols 4..7)
    for b_idx in (1, 2):
        cols = [c for c in fp["sfp28_columns"] if c["block"] == b_idx]
        bx0 = cols[0]["x_from_left_mm"][0] - 221.5 - 0.8
        bx1 = cols[-1]["x_from_left_mm"][1] - 221.5 + 0.8
        # Outer roof, floor, mid-divider, rear wall
        bm_add_box(bm, bx0, bx1, y0, y1, 30.8, 31.7, mat_idx=0)   # roof
        bm_add_box(bm, bx0, bx1, y0, y1, 6.0, 6.8, mat_idx=0)     # floor
        bm_add_box(bm, bx0, bx1, y0, y1, 17.4, 20.1, mat_idx=0)   # stacked mid-divider
        bm_add_box(bm, bx0, bx1, y1 - 1.5, y1, 6.0, 31.7, mat_idx=0)  # rear shield
        # Left & right outer walls
        bm_add_box(bm, bx0, bx0 + 0.8, y0, y1, 6.0, 31.7, mat_idx=0)
        bm_add_box(bm, bx1 - 0.8, bx1, y0, y1, 6.0, 31.7, mat_idx=0)

        # Vertical septums between columns + recessed UV-mapped SFP28 interior connectors
        for ci, col in enumerate(cols):
            cx = col["center_x_mm"]
            if ci > 0:
                sep_x = 0.5 * (cols[ci - 1]["center_x_mm"] + cx)
                bm_add_box(bm, sep_x - 0.65, sep_x + 0.65, y0, y1, 6.0, 31.7, mat_idx=0)

            # EMI spring-finger teeth along front top/bottom edges
            for ex in (-4.5, 0.0, 4.5):
                bm_add_box(bm, cx + ex - 1.0, cx + ex + 1.0, y0 - 0.4, y0 + 2.0, 31.6, 32.1, mat_idx=0)
                bm_add_box(bm, cx + ex - 1.0, cx + ex + 1.0, y0 - 0.4, y0 + 2.0, 5.6, 6.1, mat_idx=0)

            # Top & bottom recessed SFP28 connector interior plates
            for z0, z1 in (col["top_z_mm"], col["bottom_z_mm"]):
                bm_add_uv_quad(
                    bm,
                    (cx - 6.6, y0 + 16.0, z0 + 0.3),
                    (cx + 6.6, y0 + 16.0, z0 + 0.3),
                    (cx + 6.6, y0 + 16.0, z1 - 0.3),
                    (cx - 6.6, y0 + 16.0, z1 - 0.3),
                    (q2_uv[0], q2_uv[1] + 0.22, q2_uv[2], q2_uv[3]),
                    mat_idx=1,
                )

    finish_mesh_obj(
        "SFP28_Stacked_Cages_16x_Mesh",
        bm,
        [mats["stainless"], mats["ports_atlas"]],
        parent=root,
        bevel_mm=0.18,
        bevel_segs=1,
    )
    return root


def build_asic_marvell(mats: dict) -> tuple[bpy.types.Object, bpy.types.Object]:
    root = create_empty("ASIC_Marvell_98DX8525")
    regs = EMBEDDED_SPEC["textures"]["files"]["chips_labels_albedo"]["regions_uv"]
    u0, v0, u1, v1 = regs["asic_marvell_98dx8525"]
    cx, cy = -101.0, -1.0

    # 1. BGA Substrate + Silicon Package + Thermal Pad (stays on base of ASIC node)
    bm_die = bmesh.new()
    # BGA package substrate (38 x 38 x 1.8 mm)
    bm_add_box(bm_die, cx - 19.0, cx + 19.0, cy - 19.0, cy + 19.0, 7.0, 8.8, mat_idx=0)
    # Dark silicon epoxy lid (31 x 31 x 1.5 mm)
    bm_add_box(bm_die, cx - 15.5, cx + 15.5, cy - 15.5, cy + 15.5, 8.8, 10.3, mat_idx=1)
    # Laser-etched MARVELL PRESTERA 98DX8525 top quad
    bm_add_uv_quad(
        bm_die,
        (cx - 15.2, cy - 15.2, 10.38),
        (cx + 15.2, cy - 15.2, 10.38),
        (cx + 15.2, cy + 15.2, 10.38),
        (cx - 15.2, cy + 15.2, 10.38),
        (u0, v0, u1, v1),
        mat_idx=2,
    )
    # Subtle translucent-free thermal interface pad frame
    bm_add_box(bm_die, cx - 11.0, cx + 11.0, cy - 11.0, cy + 11.0, 10.42, 10.9, mat_idx=3)
    finish_mesh_obj(
        "ASIC_98DX8525_BGA_Die",
        bm_die,
        [mats["pcb_plain"], mats["plastic_black"], mats["chips_labels"], mats["thermal_pad"]],
        parent=root,
        bevel_mm=0.20,
        bevel_segs=1,
    )

    # 2. Compact Anodized Black Extruded Finned Heatsink + 4 Spring Push-Pins
    # Slightly lifts locally (+14 mm Z) at Frame 60 so the laser-etched Marvell 98DX8525 die is clearly visible!
    bm_hs = bmesh.new()
    # Extruded base block (80 x 78 x 4.5 mm, Z = 11.0 .. 15.5 mm)
    bm_add_box(bm_hs, cx - 40.0, cx + 40.0, cy - 39.0, cy + 39.0, 11.0, 15.5, mat_idx=0)
    # 15 front-to-rear airflow fins (Z = 15.5 .. 33.8 mm)
    num_fins = 15
    for fi in range(num_fins):
        fx = (cx - 38.5) + fi * (77.0 / (num_fins - 1))
        bm_add_box(bm_hs, fx - 0.72, fx + 0.72, cy - 39.0, cy + 39.0, 15.5, 33.8, mat_idx=0)
    # 4 corner spring-loaded push-pin mounts
    for px, py in [(-33.0, -33.0), (33.0, -33.0), (-33.0, 33.0), (33.0, 33.0)]:
        bm_add_cylinder(bm_hs, cx + px, cy + py, 16.5, 3.2, 14.0, axis="Z", segments=12, mat_idx=1)
        bm_add_cylinder(bm_hs, cx + px, cy + py, 24.5, 4.6, 2.2, axis="Z", segments=12, mat_idx=2)

    hs_obj = finish_mesh_obj(
        "ASIC_98DX8525_Heatsink",
        bm_hs,
        [mats["alum_black"], mats["brass"], mats["molex_white"]],
        parent=root,
        bevel_mm=0.22,
        bevel_segs=1,
    )
    return root, hs_obj


def build_mgmt_cpu_io(mats: dict) -> bpy.types.Object:
    root = create_empty("Mgmt_CPU_QCA9531_IO")
    regs = EMBEDDED_SPEC["textures"]["files"]["chips_labels_albedo"]["regions_uv"]
    q3_uv = EMBEDDED_SPEC["textures"]["files"]["ports_interior_atlas"]["quadrants_uv"]["rj45_interior"]
    q4_uv = EMBEDDED_SPEC["textures"]["files"]["ports_interior_atlas"]["quadrants_uv"]["usb_and_iec_psu"]

    bm = bmesh.new()

    # 1. Qualcomm QCA9531 Management SoC (X=+35, Y=-73)
    bm_add_box(bm, 27.0, 43.0, -81.0, -65.0, 7.0, 8.8, mat_idx=1)
    bm_add_uv_quad(
        bm,
        (27.2, -80.8, 8.86),
        (42.8, -80.8, 8.86),
        (42.8, -65.2, 8.86),
        (27.2, -65.2, 8.86),
        regs["cpu_qca9531"],
        mat_idx=2,
    )

    # 2. Micron 128MB DDR2 DRAM (X=+70, Y=-67)
    bm_add_box(bm, 62.5, 77.5, -73.0, -61.0, 7.0, 8.4, mat_idx=1)
    bm_add_uv_quad(
        bm,
        (62.7, -72.8, 8.46),
        (77.3, -72.8, 8.46),
        (77.3, -61.2, 8.46),
        (62.7, -61.2, 8.46),
        regs["dram_micron_ddr2"],
        mat_idx=2,
    )

    # 3. Winbond 32MB SPI Flash (X=+68, Y=-87)
    bm_add_box(bm, 63.0, 73.0, -91.5, -82.5, 7.0, 8.8, mat_idx=1)
    bm_add_uv_quad(
        bm,
        (63.2, -91.3, 8.86),
        (72.8, -91.3, 8.86),
        (72.8, -82.7, 8.86),
        (63.2, -82.7, 8.86),
        regs["flash_winbond_32mb"],
        mat_idx=2,
    )

    # 4. Stacked Shielded RJ45 CONSOLE / MGMT-BOOT Block (X=+3.5, Y=-129..-107, Z=6.0..31.6)
    bm_add_box(bm, -4.6, 11.6, -129.0, -107.0, 6.0, 31.6, mat_idx=0)
    # Recessed RJ45 front faces UV-mapped with Quad 3 (8 gold spring pins + LEDs)
    for z0, z1 in ((19.6, 31.2), (6.2, 17.8)):
        bm_add_uv_quad(
            bm,
            (-3.6, -129.15, z0),
            (10.6, -129.15, z0),
            (10.6, -129.15, z1),
            (-3.6, -129.15, z1),
            q3_uv,
            mat_idx=3,
        )

    # 5. Vertical USB Type-A Receptacle (X=+37.75, Y=-129..-114, Z=11.5..25.5)
    bm_add_box(bm, 34.4, 41.1, -129.0, -114.0, 11.5, 25.5, mat_idx=0)
    # Front USB-A cavity UV-mapped from Quad 4 left sub-panel (u: 0.51..0.68, v: 0.02..0.48)
    bm_add_uv_quad(
        bm,
        (34.7, -129.15, 11.8),
        (40.8, -129.15, 11.8),
        (40.8, -129.15, 25.2),
        (34.7, -129.15, 25.2),
        (0.515, 0.02, 0.675, 0.48),
        mat_idx=3,
    )

    # 6. Recessed Tactile RESET Switch (X=+22.5, Y=-127..-120, Z=16.0)
    bm_add_box(bm, 19.5, 25.5, -126.5, -120.5, 13.0, 19.0, mat_idx=0)
    bm_add_cylinder(bm, 22.5, -127.8, 16.0, 1.1, 3.0, axis="Y", segments=10, mat_idx=1)

    # 7. 4-Channel Glossy Opaque Acrylic LED Light-Pipe Array (X=+54.5, Y=-128..-108)
    bm_add_box(bm, 51.5, 57.5, -114.0, -106.0, 7.0, 29.0, mat_idx=1)
    for lz in (27.5, 22.0, 16.5, 11.0):
        bm_add_cylinder(bm, 54.5, -120.0, lz, 1.15, 16.0, axis="Y", segments=10, mat_idx=4)

    finish_mesh_obj(
        "Mgmt_CPU_QCA9531_IO_Mesh",
        bm,
        [mats["stainless"], mats["plastic_black"], mats["chips_labels"], mats["ports_atlas"], mats["light_pipe"]],
        parent=root,
        bevel_mm=0.18,
        bevel_segs=1,
    )
    return root


def build_pcb_main_switchboard(mats: dict) -> bpy.types.Object:
    root = create_empty("PCB_Main_Switchboard")
    bm = bmesh.new()

    # L-shaped FR-4 mainboard cleanly clearing PSU bays (X > 52, Y > -38)
    # Section A: Main switchboard X[-214..+52], Y[-124..+68], Z[5.0..7.0]
    # Section B: Front-right Mgmt/LED wing X[+52..+115], Y[-124..-38], Z[5.0..7.0]
    x_min, x_max = -214.0, 115.0
    y_min, y_max = -124.0, 68.0
    uv_layer = bm.loops.layers.uv.verify()

    for bx0, bx1, by0, by1 in ((-214.0, 52.0, -124.0, 68.0), (52.0, 115.0, -124.0, -38.0)):
        faces = bm_add_box(bm, bx0, bx1, by0, by1, 5.0, 7.0, mat_idx=0)
        for f in faces:
            if f.normal.z > 0.8:
                f.material_index = 1  # tex_pcb_mainboard_albedo + normal
                for l in f.loops:
                    x_mm = l.vert.co.x / MM
                    y_mm = l.vert.co.y / MM
                    u = (x_mm - x_min) / (x_max - x_min)
                    v = (y_mm - y_min) / (y_max - y_min)
                    l[uv_layer].uv = (u, v)

    # 3D Multi-phase VRM Power Inductors (5x dark ferrite chokes) + Solid Polymer Caps + MOSFETs
    for k in range(5):
        vy = -22.0 + k * 11.0
        # Ferrite power inductor (12 x 8 x 5.2 mm)
        bm_add_box(bm, -37.0, -25.0, vy - 3.8, vy + 3.8, 7.0, 12.2, mat_idx=2)
        # Solid aluminum polymer capacitor (dia 6.4 mm, height 7.5 mm) + blue stripe cap
        bm_add_cylinder(bm, -14.0, vy, 10.7, 3.2, 7.4, axis="Z", segments=14, mat_idx=3)
        bm_add_cylinder(bm, -14.0, vy, 14.45, 3.0, 0.35, axis="Z", segments=14, mat_idx=4)
        # Power MOSFET QFN package
        bm_add_box(bm, 2.5, 13.5, vy - 3.2, vy + 3.2, 7.0, 8.2, mat_idx=2)

    # 2x Precision Crystal Oscillators (25 MHz / 156.25 MHz)
    bm_add_box(bm, -54.0, -47.0, -48.0, -43.0, 7.0, 8.6, mat_idx=3)
    bm_add_box(bm, 12.0, 18.0, -56.0, -51.5, 7.0, 8.5, mat_idx=3)

    # Shrouded FAN_BUS header on rear PCB edge (X=-56..+32, Y=+56)
    bm_add_box(bm, -56.0, 32.0, 53.5, 62.0, 7.0, 13.0, mat_idx=2)
    # Heavy PSU_12V_IN vertical Molex power header (X=+41, Y=-20..+26)
    bm_add_box(bm, 35.0, 47.0, -20.0, 26.0, 7.0, 14.8, mat_idx=5)

    # 8x ENIG gold mounting hole collars
    for mx, my in [(-206, -116), (-206, 58), (-154, 44), (44, 58), (44, -116), (104, -116), (104, -44), (-100, -116)]:
        bm_add_cylinder(bm, mx, my, 7.15, 3.2, 0.4, axis="Z", segments=12, mat_idx=6)

    finish_mesh_obj(
        "PCB_Main_Switchboard_Mesh",
        bm,
        [
            mats["pcb_plain"],
            mats["pcb_tex"],
            mats["plastic_black"],
            mats["alum_silver"],
            mats["cap_blue"],
            mats["molex_white"],
            mats["gold"],
        ],
        parent=root,
        bevel_mm=0.15,
        bevel_segs=1,
        auto_box_uv=True,
    )
    return root


def build_internal_backplanes(mats: dict) -> bpy.types.Object:
    root = create_empty("Internal_Fan_PSU_Backplanes")
    bm = bmesh.new()

    # 1. Rear Vertical 4-Fan Distribution PCB (X=-192..+42, Y=+84..+86.5, Z=6.0..36.0)
    bm_add_box(bm, -192.0, 42.0, 84.0, 86.5, 6.0, 36.0, mat_idx=0)
    # 4x Blind-mate 4-pin shrouded fan headers facing +Y toward HotSwap_Fans_4x
    for fx in (12.0, -46.0, -104.0, -162.0):
        bm_add_box(bm, fx - 7.5, fx + 7.5, 86.5, 91.5, 16.0, 26.0, mat_idx=1)
        for pi in range(4):
            bm_add_box(bm, fx - 4.5 + pi * 3.0 - 0.35, fx - 4.5 + pi * 3.0 + 0.35, 87.5, 92.2, 20.5, 21.5, mat_idx=2)

    # Flat Gray 20-Conductor IDC Ribbon Cable routing from FAN_BUS (Y=+58) to Fan Backplane (Y=+84)
    bm_add_box(bm, -46.0, 24.0, 56.0, 61.0, 12.0, 17.0, mat_idx=1)   # Mainboard IDC plug
    bm_add_box(bm, -46.0, 24.0, 79.0, 84.0, 17.0, 22.0, mat_idx=1)   # Backplane IDC plug
    bm_add_box(bm, -44.0, 22.0, 58.5, 82.0, 16.0, 17.6, mat_idx=3)   # Flat gray ribbon span

    # 2. Dual-PSU 12V Redundant Power Distribution Backplane PCB (X=+58..+210, Y=-37.5..-34.5, Z=6.0..37.0)
    bm_add_box(bm, 58.0, 210.0, -37.5, -34.5, 6.0, 37.0, mat_idx=0)
    # 2x Heavy Black Blind-Mate Card-Edge Power Receptacles facing +Y (mating PSU_Module_1 & 2)
    for px in (97.0, 175.0):
        bm_add_box(bm, px - 22.0, px + 22.0, -34.5, -28.0, 14.0, 28.0, mat_idx=1)
        bm_add_box(bm, px - 18.0, px + 18.0, -31.0, -27.5, 19.5, 22.5, mat_idx=2)
    # Bundled 12V Wire Harness (Yellow +12V & Black GND thick conductors) from PSU backplane to mainboard PSU_12V_IN
    bm_add_box(bm, 58.0, 72.0, -38.0, -33.0, 14.0, 24.0, mat_idx=4)  # Backplane Molex plug
    for wi, wz in enumerate((15.5, 18.0, 20.5, 23.0)):
        m_idx = 5 if wi % 2 == 0 else 1  # alternating yellow +12V / black GND
        bm_add_box(bm, 40.0, 62.0, -36.5 + wi * 3.2, -34.0 + wi * 3.2, wz - 1.1, wz + 1.1, mat_idx=m_idx)
        bm_add_box(bm, 39.5, 42.5, -35.0 + wi * 3.2, 8.0 - wi * 5.0, wz - 1.1, wz + 1.1, mat_idx=m_idx)

    finish_mesh_obj(
        "Internal_Fan_PSU_Backplanes_Mesh",
        bm,
        [
            mats["pcb_plain"],
            mats["plastic_black"],
            mats["gold"],
            mats["ribbon_gray"],
            mats["molex_white"],
            mats["wire_yellow"],
        ],
        parent=root,
        bevel_mm=0.18,
        bevel_segs=1,
    )
    return root


def build_hotswap_fans_4x(mats: dict) -> tuple[bpy.types.Object, list[bpy.types.Object]]:
    root = create_empty("HotSwap_Fans_4x")
    regs = EMBEDDED_SPEC["textures"]["files"]["chips_labels_albedo"]["regions_uv"]
    fu0, fv0, fu1, fv1 = regs["fan_label_mthotswap"]

    fan_objs: list[bpy.types.Object] = []
    for bay in EMBEDDED_SPEC["rear_panel_layout"]["fan_bays"]:
        x0, x1 = bay["x_range_mm"]
        y0, y1 = bay["y_range_mm"]
        z0, z1 = bay["z_range_mm"]
        cx = 0.5 * (x0 + x1)
        cz = 0.5 * (z0 + z1)

        bm = bmesh.new()
        # Hot-swap cassette outer shroud (52 x 40 x 39.5 mm, Y = 90.5..132.0)
        # Build hollow walls so impeller is visible inside!
        wt = 3.2
        bm_add_box(bm, x0, x1, y0, 132.0, z1 - wt, z1, mat_idx=0)   # top wall
        bm_add_box(bm, x0, x1, y0, 132.0, z0, z0 + wt, mat_idx=0)   # bottom wall
        bm_add_box(bm, x0, x0 + 6.0, y0, 132.0, z0, z1, mat_idx=0)  # left frame + latch body
        bm_add_box(bm, x1 - 6.0, x1, y0, 132.0, z0, z1, mat_idx=0)  # right frame

        # Central motor hub + 7-blade angled axial impeller inside (Y = 104..122)
        bm_add_cylinder(bm, cx, 113.0, cz, 7.5, 16.0, axis="Y", segments=16, mat_idx=0)
        for bi in range(7):
            ang = bi * (2.0 * math.pi / 7.0)
            # Angled airfoil blade quad/prism radiating from hub
            bx_c = cx + math.cos(ang) * 12.2
            bz_c = cz + math.sin(ang) * 12.2
            mat_b = (
                Matrix.Translation((bx_c * MM, 113.0 * MM, bz_c * MM))
                @ Matrix.Rotation(ang, 4, "Y")
                @ Matrix.Rotation(math.radians(32.0), 4, "X")
                @ Matrix.Diagonal((10.5 * MM, 9.5 * MM, 1.4 * MM, 1.0))
            )
            ret = bmesh.ops.create_cube(bm, size=1.0, matrix=mat_b)
            vs = set(ret["verts"])
            for f in bm.faces:
                if all(v in vs for v in f.verts):
                    f.material_index = 0

        # Rear protective black wire/mesh finger-guard grille (Y = 131.5..133.2)
        for r_ring in (9.0, 14.5, 19.0):
            segs = 20
            for si in range(segs):
                a0 = si * 2.0 * math.pi / segs
                a1 = (si + 1) * 2.0 * math.pi / segs
                mx = cx + math.cos(0.5 * (a0 + a1)) * r_ring
                mz = cz + math.sin(0.5 * (a0 + a1)) * r_ring
                seg_len = 2.0 * r_ring * math.sin(math.pi / segs) + 0.4
                mat_r = (
                    Matrix.Translation((mx * MM, 132.4 * MM, mz * MM))
                    @ Matrix.Rotation(0.5 * (a0 + a1) + math.pi / 2.0, 4, "Y")
                    @ Matrix.Diagonal((seg_len * MM, 1.2 * MM, 1.1 * MM, 1.0))
                )
                ret = bmesh.ops.create_cube(bm, size=1.0, matrix=mat_r)
                vs = set(ret["verts"])
                for f in bm.faces:
                    if all(v in vs for v in f.verts):
                        f.material_index = 1
        # Cross support spokes of finger guard
        bm_add_box(bm, cx - 19.5, cx + 19.5, 131.8, 133.0, cz - 0.8, cz + 0.8, mat_idx=1)
        bm_add_box(bm, cx - 0.8, cx + 0.8, 131.8, 133.0, cz - 19.0, cz + 19.0, mat_idx=1)

        # Green/gray thumb-release latch & rear extraction handle (Y = 132.0..138.5)
        bm_add_box(bm, x0 + 1.0, x0 + 5.5, 132.0, 137.5, cz - 6.0, cz + 6.0, mat_idx=2)  # thumb latch
        bm_add_box(bm, x1 - 5.2, x1 - 1.2, 132.0, 138.5, cz - 9.0, cz - 6.5, mat_idx=1)
        bm_add_box(bm, x1 - 5.2, x1 - 1.2, 132.0, 138.5, cz + 6.5, cz + 9.0, mat_idx=1)
        bm_add_box(bm, x1 - 5.2, x1 - 1.2, 136.5, 138.5, cz - 9.0, cz + 9.0, mat_idx=1)

        # Front blind-mate connector plug (Y = 89.0..91.0)
        bm_add_box(bm, cx - 6.0, cx + 6.0, 89.0, 91.0, cz - 4.0, cz + 4.0, mat_idx=0)

        # Top UV-mapped MT-HotSwapFan label sticker
        bm_add_uv_quad(
            bm,
            (cx - 16.0, 98.0, z1 + 0.12),
            (cx + 16.0, 98.0, z1 + 0.12),
            (cx + 16.0, 126.0, z1 + 0.12),
            (cx - 16.0, 126.0, z1 + 0.12),
            (fu0, fv0, fu1, fv1),
            mat_idx=3,
        )

        fobj = finish_mesh_obj(
            bay["node"],
            bm,
            [mats["plastic_black"], mats["alum_black"], mats["psu_green"], mats["chips_labels"]],
            parent=root,
            bevel_mm=0.22,
            bevel_segs=1,
        )
        fan_objs.append(fobj)

    return root, fan_objs


def build_hotswap_psus_2x(mats: dict) -> tuple[bpy.types.Object, list[bpy.types.Object]]:
    root = create_empty("HotSwap_PSUs_2x")
    regs = EMBEDDED_SPEC["textures"]["files"]["chips_labels_albedo"]["regions_uv"]
    pu0, pv0, pu1, pv1 = regs["psu_label_12pow150"]

    psu_objs: list[bpy.types.Object] = []
    for idx, bay in enumerate(EMBEDDED_SPEC["rear_panel_layout"]["psu_bays"]):
        x0, x1 = bay["x_range_mm"]
        y0, y1 = bay["y_range_mm"]
        z0, z1 = bay["z_range_mm"]
        cx = 0.5 * (x0 + x1)
        cz = 0.5 * (z0 + z1)
        led_mat = mats["MT_LED_PWR1"] if idx == 0 else mats["MT_LED_PWR2"]

        bm = bmesh.new()
        # Main galvanized steel 12POW150 PSU body (74 x 164 x 39 mm, Y = -32.0..132.0)
        bm_add_box(bm, x0, x1, -32.0, 132.0, z0, z1, mat_idx=0)
        # Front gold card-edge blind-mate power fingers (Y = -32.5..-31.5)
        bm_add_box(bm, cx - 18.0, cx + 18.0, -32.5, -31.0, cz - 1.5, cz + 1.5, mat_idx=5)

        # Dark gunmetal rear faceplate (Y = 132.0..133.2)
        bm_add_box(bm, x0 + 0.5, x1 - 0.5, 132.0, 133.2, z0 + 0.5, z1 - 0.5, mat_idx=1)

        # Recessed IEC C14 3-prong AC inlet + 12POW150 silkscreen on rear face (facing +Y!)
        # Note: facing +Y, viewer's left is +X, viewer's right is -X!
        # Map Quad 4 right sub-panel (u: 0.695..0.99, v: 0.015..0.485)
        bm_add_uv_quad(
            bm,
            (x1 - 5.0, 133.32, z0 + 4.0),
            (cx + 2.0, 133.32, z0 + 4.0),
            (cx + 2.0, 133.32, z1 - 4.0),
            (x1 - 5.0, 133.32, z1 - 4.0),
            (0.695, 0.015, 0.99, 0.485),
            mat_idx=4,
        )

        # Perforated exhaust vent grille on the other half of rear PSU face (X = x0+8 .. cx-2)
        for gx in range(4):
            for gz in range(5):
                vx = x0 + 11.0 + gx * 5.8
                vz = z0 + 7.0 + gz * 6.2
                bm_add_box(bm, vx - 2.0, vx + 2.0, 132.4, 133.35, vz - 2.0, vz + 2.0, mat_idx=6)

        # Bright green hot-swap release latch on rear edge
        bm_add_box(bm, x0 + 1.5, x0 + 8.5, 132.0, 138.8, z0 + 5.0, z1 - 5.0, mat_idx=2)

        # Matte black steel U-shaped pull handle (Y = 133.0..140.5)
        bm_add_box(bm, cx - 2.0, cx + 1.0, 133.0, 140.5, z0 + 6.0, z0 + 9.0, mat_idx=1)
        bm_add_box(bm, cx - 2.0, cx + 1.0, 133.0, 140.5, z1 - 9.0, z1 - 6.0, mat_idx=1)
        bm_add_box(bm, cx - 2.0, cx + 1.0, 138.2, 140.5, z0 + 6.0, z1 - 6.0, mat_idx=1)

        # AC power-cord retention wire bail clip
        bm_add_box(bm, x1 - 5.5, x1 - 4.2, 133.0, 137.5, cz - 7.0, cz + 7.0, mat_idx=0)

        # Rear green PSU OK status LED
        bm_add_cylinder(bm, x0 + 12.0, 133.5, z1 - 4.5, 1.3, 1.2, axis="Y", segments=10, mat_idx=7)

        # Top UV-mapped MikroTik 12POW150 150W industrial rating sticker
        bm_add_uv_quad(
            bm,
            (x0 + 6.0, 20.0, z1 + 0.12),
            (x1 - 6.0, 20.0, z1 + 0.12),
            (x1 - 6.0, 118.0, z1 + 0.12),
            (x0 + 6.0, 118.0, z1 + 0.12),
            (pu0, pv0, pu1, pv1),
            mat_idx=3,
        )

        pobj = finish_mesh_obj(
            bay["node"],
            bm,
            [
                mats["galvanized"],
                mats["alum_black"],
                mats["psu_green"],
                mats["chips_labels"],
                mats["ports_atlas"],
                mats["gold"],
                mats["dark_cavity"],
                led_mat,
            ],
            parent=root,
            bevel_mm=0.28,
            bevel_segs=1,
        )
        psu_objs.append(pobj)

    return root, psu_objs


def build_chassis_base_tray(mats: dict) -> bpy.types.Object:
    root = create_empty("Chassis_Base_Tray")
    regs = EMBEDDED_SPEC["textures"]["files"]["chips_labels_albedo"]["regions_uv"]
    cu0, cv0, cu1, cv1 = regs["chassis_serial_compliance"]

    bm = bmesh.new()

    # 1. Bottom steel pan (Z = 0.5 .. 2.3 mm) + 4x rubber pads strictly flush at Z = 0.000!
    bm_add_box(bm, -221.5, 221.5, -131.0, 132.5, 0.5, 2.3, mat_idx=0)
    for fx in (-196.0, 196.0):
        for fy in (-104.0, 104.0):
            bm_add_cylinder(bm, fx, fy, 0.25, 9.0, 0.5, axis="Z", segments=18, mat_idx=1)

    # 2. Lower stepped side walls (Z = 0.5 .. 21.5 mm) meeting Chassis_Top_Cover cleanly
    bm_add_box(bm, -221.5, -219.5, -131.0, 132.5, 0.5, 21.5, mat_idx=0)
    bm_add_box(bm, 219.5, 221.5, -131.0, 132.5, 0.5, 21.5, mat_idx=0)
    # Recessed dark side ventilation louvers along left & right lower chassis walls
    for sx in (-221.6, 221.6):
        for ly in range(-50, 70, 12):
            bm_add_box(bm, sx - 0.15, sx + 0.15, ly, ly + 6.0, 6.0, 15.0, mat_idx=4)

    # 3. Rear steel bulkhead wall (Y = 130.5..132.5, Z = 0.5..42.5) with TRUE 3D punched cutouts
    # for 2x PSU bays and 4x Fan bays!
    rear_cuts: list[tuple[float, float, float, float]] = []
    for bay in EMBEDDED_SPEC["rear_panel_layout"]["psu_bays"]:
        rear_cuts.append((bay["x_range_mm"][0] - 0.5, bay["x_range_mm"][1] + 0.5, bay["z_range_mm"][0] - 0.4, bay["z_range_mm"][1] + 0.4))
    for bay in EMBEDDED_SPEC["rear_panel_layout"]["fan_bays"]:
        rear_cuts.append((bay["x_range_mm"][0] - 0.5, bay["x_range_mm"][1] + 0.5, bay["z_range_mm"][0] - 0.4, bay["z_range_mm"][1] + 0.4))

    bm_add_plate_with_cutouts(
        bm,
        x_min=-221.5,
        x_max=221.5,
        z_min=0.5,
        z_max=42.5,
        y_front=130.5,
        y_back=132.5,
        cutouts=rear_cuts,
        mat_idx=0,
    )

    # 4. Internal PSU bay divider bulkhead (X = 56..58) & center rail between PSU1 & PSU2 (X = 135..137)
    bm_add_box(bm, 56.0, 58.0, -34.0, 130.5, 2.3, 41.0, mat_idx=0)
    bm_add_box(bm, 135.2, 136.8, -32.0, 130.5, 2.3, 40.0, mat_idx=0)
    # Fan bay guide dividers (Y = 90..130.5)
    for fx in (-17.0, -75.0, -133.0, -191.0, 41.0):
        bm_add_box(bm, fx - 1.0, fx + 1.0, 90.0, 130.5, 2.3, 40.5, mat_idx=0)

    # 5. Internal brass M3 PCB standoffs (Z = 2.3..5.0 mm)
    for mx, my in [(-206, -116), (-206, 58), (-154, 44), (44, 58), (44, -116), (104, -116), (104, -44), (-100, -116)]:
        bm_add_cylinder(bm, mx, my, 3.65, 2.8, 2.7, axis="Z", segments=8, mat_idx=2)

    # 6. Rear Chassis Grounding Screw (GND) at X=-208, Y=+132.5, Z=18.0
    gnd = EMBEDDED_SPEC["rear_panel_layout"]["grounding_lug"]["center_mm"]
    bm_add_cylinder(bm, gnd[0], gnd[1] + 1.0, gnd[2], 5.2, 1.5, axis="Y", segments=16, mat_idx=2)
    bm_add_cylinder(bm, gnd[0], gnd[1] + 3.0, gnd[2], 3.4, 3.5, axis="Y", segments=16, mat_idx=3)

    # 7. Chassis serial & compliance sticker on rear-right bulkhead panel + underside
    bm_add_uv_quad(
        bm,
        (-192.0, 132.65, 26.0),
        (-218.0, 132.65, 26.0),
        (-218.0, 132.65, 39.0),
        (-192.0, 132.65, 39.0),
        (cu0, cv0, cu1, cv1),
        mat_idx=5,
    )
    bm_add_uv_quad(
        bm,
        (-60.0, 35.0, 0.42),
        (60.0, 35.0, 0.42),
        (60.0, -35.0, 0.42),
        (-60.0, -35.0, 0.42),
        (cu0, cv0, cu1, cv1),
        mat_idx=5,
    )

    finish_mesh_obj(
        "Chassis_Base_Tray_Mesh",
        bm,
        [
            mats["base_tray"],
            mats["rubber_foot"],
            mats["brass"],
            mats["screw_steel"],
            mats["dark_cavity"],
            mats["chips_labels"],
        ],
        parent=root,
        bevel_mm=0.25,
        bevel_segs=1,
    )
    return root


# ---------------------------------------------------------------------------
# 4. Keyframe Animation (Frame 1 Assembled -> Frame 60 Exploded @ 24 fps)
# ---------------------------------------------------------------------------

def apply_exploded_animation(node_map: dict[str, bpy.types.Object], asic_hs_obj: bpy.types.Object):
    scene = bpy.context.scene
    scene.render.fps = 24
    scene.frame_start = 1
    scene.frame_end = 60

    def key_loc(obj: bpy.types.Object, offset_mm: list[float]):
        obj.location = (0.0, 0.0, 0.0)
        obj.keyframe_insert(data_path="location", frame=1)
        obj.location = (offset_mm[0] * MM, offset_mm[1] * MM, offset_mm[2] * MM)
        obj.keyframe_insert(data_path="location", frame=60)
        if obj.animation_data and obj.animation_data.action:
            for fc in obj.animation_data.action.fcurves:
                for kp in fc.keyframe_points:
                    kp.interpolation = "BEZIER"

    for n in EMBEDDED_SPEC["glb_nodes"]:
        obj = node_map.get(n["id"])
        if obj is not None:
            key_loc(obj, n["exploded_offset_mm"])
        for ch in n.get("children", []):
            ch_obj = node_map.get(ch["id"])
            if ch_obj is not None and any(abs(v) > 1e-6 for v in ch["local_exploded_offset_mm"]):
                key_loc(ch_obj, ch["local_exploded_offset_mm"])

    # Slightly lift the ASIC heatsink locally (+14 mm Z) at Frame 60 to reveal laser-etched Marvell 98DX8525 BGA!
    key_loc(asic_hs_obj, [0.0, 0.0, 14.0])


# ---------------------------------------------------------------------------
# 5. Studio Lighting, Cyclorama Floor & Hero Cameras (Only when NOT exporting GLB)
# ---------------------------------------------------------------------------

def setup_studio_and_camera():
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Punchy"
    except Exception:
        pass
    scene.view_settings.exposure = -0.25
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    scene.cycles.denoising_prefilter = "ACCURATE"

    # Seamless dark datacenter studio world (#0c1018 tone, subtle gradient)
    world = bpy.data.worlds.new("CRS518_Studio_World")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = hex_to_rgba("#0c1018")
    bg.inputs["Strength"].default_value = 0.72
    wout = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(bg.outputs["Background"], wout.inputs["Surface"])

    # Seamless large circular dark slate reflective datacenter floor (16m diameter, NO harsh corners!)
    bm_fl = bmesh.new()
    bmesh.ops.create_circle(
        bm_fl,
        cap_ends=True,
        cap_tris=True,
        segments=64,
        radius=8.0,
        matrix=Matrix.Translation((0.0, 0.0, -0.0002)),
    )
    fl_mat = bpy.data.materials.new("MT_Studio_Floor")
    fl_mat.use_nodes = True
    fnt = fl_mat.node_tree
    fnt.nodes.clear()
    fout = fnt.nodes.new("ShaderNodeOutputMaterial")
    fbsdf = fnt.nodes.new("ShaderNodeBsdfPrincipled")
    fnt.links.new(fbsdf.outputs["BSDF"], fout.inputs["Surface"])
    fbsdf.inputs["Base Color"].default_value = hex_to_rgba("#0c1018")
    fbsdf.inputs["Metallic"].default_value = 0.12
    fbsdf.inputs["Coat Weight"].default_value = 0.18
    fbsdf.inputs["Coat Roughness"].default_value = 0.28
    fbsdf.inputs["Transmission Weight"].default_value = 0.0

    # Subtle radial roughness gradient: sleek satin reflection under switch (0.24) -> matte outer fade (0.62)
    tc = fnt.nodes.new("ShaderNodeTexCoord")
    mp = fnt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.1, 1.1, 1.0)
    grad = fnt.nodes.new("ShaderNodeTexGradient")
    grad.gradient_type = "QUADRATIC_SPHERE"
    mrange = fnt.nodes.new("ShaderNodeMapRange")
    mrange.inputs["From Min"].default_value = 0.0
    mrange.inputs["From Max"].default_value = 1.0
    mrange.inputs["To Min"].default_value = 0.62
    mrange.inputs["To Max"].default_value = 0.24
    fnt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    fnt.links.new(mp.outputs["Vector"], grad.inputs["Vector"])
    fnt.links.new(grad.outputs["Fac"], mrange.inputs["Value"])
    fnt.links.new(mrange.outputs["Result"], fbsdf.inputs["Roughness"])

    finish_mesh_obj("Studio_Floor", bm_fl, [fl_mat], parent=None, bevel_mm=0.0)

    # Balanced four-point dark-studio softbox rig with crisp rim lighting & zero highlight blowout
    def add_area(name: str, loc, target, energy: float, size_x: float, size_y: float, color=(1.0, 1.0, 1.0)):
        ldata = bpy.data.lights.new(name=name, type="AREA")
        ldata.energy = energy
        ldata.shape = "RECTANGLE"
        ldata.size = size_x
        ldata.size_y = size_y
        ldata.color = color
        lobj = bpy.data.objects.new(name=name, object_data=ldata)
        bpy.context.collection.objects.link(lobj)
        lobj.location = Vector(loc)
        direction = Vector(target) - lobj.location
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        return lobj

    add_area("Key_Light", (-0.68, -0.88, 0.72), (0.0, 0.0, 0.04), 78.0, 0.85, 0.50, (1.0, 0.98, 0.96))
    add_area("Fill_Light", (0.85, -0.62, 0.46), (0.0, 0.0, 0.04), 40.0, 0.95, 0.60, (0.86, 0.93, 1.0))
    add_area("Rim_Light", (0.22, 1.02, 0.58), (0.0, 0.0, 0.05), 88.0, 1.15, 0.40, (0.92, 0.96, 1.0))
    add_area("Top_Softbox", (0.0, -0.05, 1.20), (0.0, 0.0, 0.02), 24.0, 1.15, 0.65, (1.0, 1.0, 1.0))

    # Hero camera framed cleanly with generous margin for TARGET_MODE
    cdata = bpy.data.cameras.new("Main_Camera")
    cdata.lens = 50.0
    cdata.clip_start = 0.01
    cdata.clip_end = 50.0
    cam = bpy.data.objects.new("Main_Camera", cdata)
    bpy.context.collection.objects.link(cam)
    if TARGET_MODE == "exploded":
        cam.location = Vector((-0.78, -1.04, 0.58))
        target = Vector((0.0, 0.0, 0.115))
    else:
        cam.location = Vector((-0.40, -0.66, 0.25))
        target = Vector((0.0, -0.01, 0.022))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam


# ---------------------------------------------------------------------------
# 6. Main Entrypoint
# ---------------------------------------------------------------------------

def main():
    # Clean scene
    bpy.ops.wm.read_factory_settings(use_empty=True)
    imgs = unpack_textures()
    mats = build_materials(imgs)

    # Top-level canonical scene root
    crs_root = create_empty("CRS518_Root")

    # Build all 13 canonical assemblies and parent cleanly under CRS518_Root
    node_map: dict[str, bpy.types.Object] = {"CRS518_Root": crs_root}
    node_map["Chassis_Top_Cover"] = build_chassis_top_cover(mats)
    node_map["Status_Telemetry_Plate"] = bpy.data.objects.get("Status_Telemetry_Plate")
    node_map["Front_IO_Faceplate"] = build_front_io_faceplate(mats)

    rack_root, ear_l, ear_r = build_rack_ears_k54(mats)
    node_map["Rack_Ears_K54"] = rack_root
    node_map["Rack_Ear_Left"] = ear_l
    node_map["Rack_Ear_Right"] = ear_r

    opt_root, opt_children = build_pluggable_optics_kit(mats)
    node_map["Pluggable_Optics_Kit"] = opt_root
    for oc in opt_children:
        node_map[oc.name] = oc

    node_map["QSFP28_Cages_Heatsinks"] = build_qsfp28_cages_heatsinks(mats)
    node_map["SFP28_Stacked_Cages_16x"] = build_sfp28_stacked_cages(mats)

    asic_root, asic_hs = build_asic_marvell(mats)
    node_map["ASIC_Marvell_98DX8525"] = asic_root

    node_map["Mgmt_CPU_QCA9531_IO"] = build_mgmt_cpu_io(mats)
    node_map["PCB_Main_Switchboard"] = build_pcb_main_switchboard(mats)
    node_map["Internal_Fan_PSU_Backplanes"] = build_internal_backplanes(mats)

    fan_root, fan_children = build_hotswap_fans_4x(mats)
    node_map["HotSwap_Fans_4x"] = fan_root
    for fc in fan_children:
        node_map[fc.name] = fc

    psu_root, psu_children = build_hotswap_psus_2x(mats)
    node_map["HotSwap_PSUs_2x"] = psu_root
    for pc in psu_children:
        node_map[pc.name] = pc

    node_map["Chassis_Base_Tray"] = build_chassis_base_tray(mats)

    # Parent all 13 canonical top-level nodes under CRS518_Root
    for n in EMBEDDED_SPEC["glb_nodes"]:
        obj = node_map.get(n["id"])
        if obj is not None and obj.parent is None:
            obj.parent = crs_root

    # Apply deterministic Frame 1 -> Frame 60 exploded animation
    apply_exploded_animation(node_map, asic_hs)

    # Pack all images so crs518_master.blend is self-contained
    bpy.ops.file.pack_all()

    # Set active frame for target mode
    scene = bpy.context.scene
    scene.frame_set(60 if TARGET_MODE == "exploded" else 1)

    if not FOR_GLB_EXPORT:
        setup_studio_and_camera()

    # Save master blend inside Colab workspace for fast downstream exports / renders / turntable
    MASTER_BLEND_PATH.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(MASTER_BLEND_PATH))

    # Print compact build telemetry (triangle count + Frame 1 bottom Z check)
    total_tris = 0
    min_z = 1e9
    max_z = -1e9
    scene.frame_set(1)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in bpy.data.objects:
        if obj.type == "MESH" and obj.name != "Studio_Floor":
            ev = obj.evaluated_get(depsgraph)
            me = ev.to_mesh()
            me.calc_loop_triangles()
            total_tris += len(me.loop_triangles)
            for corner in obj.bound_box:
                w = obj.matrix_world @ Vector(corner)
                min_z = min(min_z, w.z)
                max_z = max(max_z, w.z)
            ev.to_mesh_clear()

    scene.frame_set(60 if TARGET_MODE == "exploded" else 1)
    print(
        f"[CRS518_BUILD_SUMMARY] mode={TARGET_MODE} for_glb={FOR_GLB_EXPORT} "
        f"total_tris={total_tris} frame1_min_z_mm={min_z*1000.0:.2f} frame1_max_z_mm={max_z*1000.0:.2f} "
        f"master_blend={MASTER_BLEND_PATH}"
    )


main()
