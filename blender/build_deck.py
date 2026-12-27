#!/usr/bin/env python3
"""
Kazetofon-K1 — Procedural Photorealistic 3D Cassette Deck in Blender 4.0+

Faithfully models the classic brushed-aluminum stereo cassette deck (Sony TC-U2
industrial design) in real-world metric dimensions (430 mm x 172 mm), builds
PBR anisotropic brushed-metal & studio lighting shaders, saves a self-contained
`.blend` project file, and renders:
  - Hero studio beauty views (front & 3/4 perspective)
  - Pixel-aligned layered UI sprite assets + exact camera-projected layout.json
    for the Windows desktop audio player.

Usage:
  blender --background --python blender/build_deck.py -- --mode hero
  blender --background --python blender/build_deck.py -- --mode assets
  blender --background --python blender/build_deck.py -- --mode all --brand kazetofon
"""

import argparse
import json
import math
import os
import sys

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector
from bpy_extras.object_utils import world_to_camera_view

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(SCRIPT_DIR)
TEX_DIR = os.path.join(SCRIPT_DIR, "textures")
RENDER_DIR = os.path.join(REPO_DIR, "renders")
ASSETS_DIR = os.path.join(REPO_DIR, "src", "assets", "deck")
BLEND_PATH = os.path.join(SCRIPT_DIR, "kazetofon_k1.blend")

FONT_SERIF_BOLD = "/usr/share/fonts/opentype/urw-base35/C059-Bold.otf"
FONT_SANS_BOLD = "/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf"

# Real-world metric faceplate dimensions (meters)
W = 0.430  # 430 mm width
H = 0.172  # 172 mm height (aspect 2.500)
FACE_T = 0.006  # 6 mm brushed aluminum faceplate slab


def ux(u_pct: float) -> float:
    """Convert horizontal faceplate percentage (0=left, 100=right) to world X."""
    return (u_pct / 100.0 - 0.5) * W


def vz(v_pct: float) -> float:
    """Convert vertical faceplate percentage (0=top, 100=bottom) to world Z."""
    return (0.5 - v_pct / 100.0) * H


def uw(dw_pct: float) -> float:
    return (dw_pct / 100.0) * W


def vh(dh_pct: float) -> float:
    return (dh_pct / 100.0) * H


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def get_or_create_collection(name: str, parent=None):
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    col = bpy.data.collections.new(name)
    if parent is None:
        bpy.context.scene.collection.children.link(col)
    else:
        parent.children.link(col)
    return col


def link_obj(obj, col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def set_smooth_with_bevel(obj, bevel_width=0.0005, segments=2):
    if bevel_width > 0:
        mod = obj.modifiers.new("Bevel", "BEVEL")
        mod.width = bevel_width
        mod.segments = segments
        mod.limit_method = "ANGLE"
        mod.angle_limit = math.radians(32.0)
        mod.harden_normals = False
    for poly in obj.data.polygons:
        poly.use_smooth = True
    # Blender 4.0 auto smooth angle via mesh edge sharpness or weighted normals
    if hasattr(obj.data, "use_auto_smooth"):
        obj.data.use_auto_smooth = True
        obj.data.auto_smooth_angle = math.radians(35.0)


def create_box(name: str, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float,
               col, mat=None, bevel: float = 0.0004, segments: int = 2):
    """Create a box spanning [x0..x1] x [y0..y1] x [z0..z1], origin at box center."""
    cx, cy, cz = (x0 + x1) * 0.5, (y0 + y1) * 0.5, (z0 + z1) * 0.5
    sx, sy, sz = abs(x1 - x0), abs(y1 - y0), abs(z1 - z0)
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((sx, sy, sz, 1.0)))
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = (cx, cy, cz)
    link_obj(obj, col)
    if mat is not None:
        obj.data.materials.append(mat)
    if bevel > 0:
        set_smooth_with_bevel(obj, bevel_width=bevel, segments=segments)
    return obj


def create_cylinder_y(name: str, cx: float, cy: float, cz: float, radius: float, depth: float,
                      col, mat=None, verts: int = 64, bevel: float = 0.0004):
    """Create a cylinder oriented along the Y axis (facing the camera)."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    rot = Matrix.Rotation(math.radians(90.0), 4, "X")
    bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=False, segments=verts,
        radius1=radius, radius2=radius, depth=depth, matrix=rot
    )
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = (cx, cy, cz)
    link_obj(obj, col)
    if mat is not None:
        obj.data.materials.append(mat)
    set_smooth_with_bevel(obj, bevel_width=bevel, segments=2)
    return obj


def apply_planar_xz_uv(obj, x_min: float, x_max: float, z_min: float, z_max: float):
    """Assign exact planar UVs mapping [x_min..x_max] -> U[0..1], [z_min..z_max] -> V[0..1]."""
    mesh = obj.data
    if not mesh.uv_layers:
        mesh.uv_layers.new(name="UVMap")
    uv_layer = mesh.uv_layers.active.data
    dx = max(1e-6, x_max - x_min)
    dz = max(1e-6, z_max - z_min)
    mat_w = obj.matrix_world
    for poly in mesh.polygons:
        for loop_idx in poly.loop_indices:
            v = mesh.vertices[mesh.loops[loop_idx].vertex_index]
            co = mat_w @ v.co
            u = (co.x - x_min) / dx
            vv = (co.z - z_min) / dz
            uv_layer[loop_idx].uv = (u, vv)


def load_image_safe(filename: str, colorspace: str = "sRGB"):
    path = os.path.join(TEX_DIR, filename)
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = colorspace
    return img


# ---------------------------------------------------------------------------
# MATERIALS (PBR Cycles)
# ---------------------------------------------------------------------------

def build_materials():
    mats = {}
    brushed_img = load_image_safe("brushed_metal_horiz.png", "Non-Color")
    face_silk = load_image_safe("faceplate_silkscreen.png", "sRGB")
    door_silk = load_image_safe("door_silkscreen.png", "sRGB")
    vu_plate_img = load_image_safe("vu_scale_plate.png", "sRGB")

    def make_brushed_aluminum(name, base_col=(0.58, 0.59, 0.60, 1.0), metallic=0.90,
                              rough_lo=0.17, rough_hi=0.36, vertical=False,
                              silk_img=None, bump_str=0.065, scale=(1.5, 2.8, 1.0)):
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()

        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

        tex_coord = nt.nodes.new("ShaderNodeTexCoord")
        mapping = nt.nodes.new("ShaderNodeMapping")
        if vertical:
            mapping.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(90.0))
        mapping.inputs["Scale"].default_value = scale

        if silk_img is not None:
            nt.links.new(tex_coord.outputs["UV"], mapping.inputs["Vector"])
        else:
            # Map Object (X, Z) onto 2D image (U, V) so front-facing (-Y) brushed streaks display crisply!
            sep = nt.nodes.new("ShaderNodeSeparateXYZ")
            comb = nt.nodes.new("ShaderNodeCombineXYZ")
            nt.links.new(tex_coord.outputs["Object"], sep.inputs["Vector"])
            nt.links.new(sep.outputs["X"], comb.inputs["X"])
            nt.links.new(sep.outputs["Z"], comb.inputs["Y"])
            nt.links.new(comb.outputs["Vector"], mapping.inputs["Vector"])

        tex_grain = nt.nodes.new("ShaderNodeTexImage")
        tex_grain.image = brushed_img
        tex_grain.extension = "REPEAT"
        nt.links.new(mapping.outputs["Vector"], tex_grain.inputs["Vector"])

        # Roughness variation from brushed grain
        map_r = nt.nodes.new("ShaderNodeMapRange")
        map_r.inputs["To Min"].default_value = rough_lo
        map_r.inputs["To Max"].default_value = rough_hi
        nt.links.new(tex_grain.outputs["Color"], map_r.inputs["Value"])

        # Subtle albedo streak modulation so horizontal/vertical hairlines read crisply
        mix_col = nt.nodes.new("ShaderNodeMix")
        mix_col.data_type = "RGBA"
        mix_col.inputs["A"].default_value = base_col
        mix_col.inputs["B"].default_value = (base_col[0] * 0.78, base_col[1] * 0.78, base_col[2] * 0.79, 1.0)
        map_c = nt.nodes.new("ShaderNodeMapRange")
        map_c.inputs["To Min"].default_value = 0.0
        map_c.inputs["To Max"].default_value = 0.28
        nt.links.new(tex_grain.outputs["Color"], map_c.inputs["Value"])
        nt.links.new(map_c.outputs["Result"], mix_col.inputs["Factor"])

        # Micro-bump from brushed grain
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = bump_str
        bump.inputs["Distance"].default_value = 0.00018
        nt.links.new(tex_grain.outputs["Color"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Anisotropic"].default_value = 0.42
        bsdf.inputs["Anisotropic Rotation"].default_value = 0.25 if vertical else 0.0

        if silk_img is not None:
            tex_silk = nt.nodes.new("ShaderNodeTexImage")
            tex_silk.image = silk_img
            tex_silk.extension = "CLIP"
            nt.links.new(tex_coord.outputs["UV"], tex_silk.inputs["Vector"])

            # Mix metallic silver with jet-black matte silkscreen ink using ink Alpha
            ink_mix = nt.nodes.new("ShaderNodeMix")
            ink_mix.data_type = "RGBA"
            nt.links.new(tex_silk.outputs["Alpha"], ink_mix.inputs["Factor"])
            nt.links.new(mix_col.outputs["Result"], ink_mix.inputs["A"])
            ink_mix.inputs["B"].default_value = (0.008, 0.009, 0.011, 1.0)
            nt.links.new(ink_mix.outputs["Result"], bsdf.inputs["Base Color"])

            # Ink is strictly non-metallic, rough, and low-specular so studio glare never washes out text
            met_mix = nt.nodes.new("ShaderNodeMapRange")
            met_mix.inputs["To Min"].default_value = metallic
            met_mix.inputs["To Max"].default_value = 0.0
            nt.links.new(tex_silk.outputs["Alpha"], met_mix.inputs["Value"])
            nt.links.new(met_mix.outputs["Result"], bsdf.inputs["Metallic"])

            rgh_mix = nt.nodes.new("ShaderNodeMix")
            rgh_mix.data_type = "FLOAT"
            nt.links.new(tex_silk.outputs["Alpha"], rgh_mix.inputs["Factor"])
            nt.links.new(map_r.outputs["Result"], rgh_mix.inputs["A"])
            rgh_mix.inputs["B"].default_value = 0.82
            nt.links.new(rgh_mix.outputs["Result"], bsdf.inputs["Roughness"])

            spec_mix = nt.nodes.new("ShaderNodeMapRange")
            spec_mix.inputs["To Min"].default_value = 0.5
            spec_mix.inputs["To Max"].default_value = 0.04
            nt.links.new(tex_silk.outputs["Alpha"], spec_mix.inputs["Value"])
            nt.links.new(spec_mix.outputs["Result"], bsdf.inputs["Specular IOR Level"])
        else:
            nt.links.new(mix_col.outputs["Result"], bsdf.inputs["Base Color"])
            nt.links.new(map_r.outputs["Result"], bsdf.inputs["Roughness"])

        return mat

    # 1. Faceplate brushed aluminum + silkscreen
    mats["faceplate"] = make_brushed_aluminum(
        "Mat_Faceplate", base_col=(0.60, 0.61, 0.62, 1.0), metallic=0.88,
        rough_lo=0.18, rough_hi=0.36, vertical=False, silk_img=face_silk,
        bump_str=0.065, scale=(1.4, 3.2, 1.0)
    )
    # 2. Door lower plate brushed aluminum + AUTO SHUT OFF silkscreen
    mats["door_lower"] = make_brushed_aluminum(
        "Mat_DoorLower", base_col=(0.61, 0.62, 0.63, 1.0), metallic=0.88,
        rough_lo=0.18, rough_hi=0.34, vertical=False, silk_img=door_silk,
        bump_str=0.06, scale=(1.2, 2.2, 1.0)
    )
    # 3. Horizontal brushed aluminum (door bezel, internal backplate, trim)
    mats["alu_horiz"] = make_brushed_aluminum(
        "Mat_AluHoriz", base_col=(0.56, 0.57, 0.585, 1.0), metallic=0.90,
        rough_lo=0.17, rough_hi=0.35, vertical=False, silk_img=None,
        bump_str=0.06, scale=(4.5, 16.0, 1.0)
    )
    # 4. Vertical brushed aluminum (VU side pillars, power button)
    mats["alu_vert"] = make_brushed_aluminum(
        "Mat_AluVert", base_col=(0.53, 0.54, 0.555, 1.0), metallic=0.91,
        rough_lo=0.19, rough_hi=0.38, vertical=True, silk_img=None,
        bump_str=0.075, scale=(4.5, 16.0, 1.0)
    )
    # 5. Polished bright silver (chrome accents, jack rings)
    mat_chrome = bpy.data.materials.new("Mat_Chrome")
    mat_chrome.use_nodes = True
    bsdf = mat_chrome.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.86, 0.87, 0.89, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.97
    bsdf.inputs["Roughness"].default_value = 0.10
    mats["chrome"] = mat_chrome

    # 5b. Luminous bright silver-chrome for raised 3D KAZETOFON nameplate badge
    mat_badge = bpy.data.materials.new("Mat_BadgeSilver")
    mat_badge.use_nodes = True
    bsdf = mat_badge.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.95, 0.96, 0.98, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.62
    bsdf.inputs["Roughness"].default_value = 0.16
    bsdf.inputs["Coat Weight"].default_value = 0.6
    mats["badge_silver"] = mat_badge

    # 6. Satin silver aluminum (outer knob collar, piano key tops, levers)
    mat_satin = bpy.data.materials.new("Mat_SatinSilver")
    mat_satin.use_nodes = True
    bsdf = mat_satin.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.64, 0.65, 0.665, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.94
    bsdf.inputs["Roughness"].default_value = 0.17
    mats["satin_silver"] = mat_satin

    # 7. Radial anisotropic turned aluminum (REC LEVEL knob face & cassette thumbscrews!)
    mat_spun = bpy.data.materials.new("Mat_SpunAluminum")
    mat_spun.use_nodes = True
    nt = mat_spun.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.66, 0.67, 0.685, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.97
    bsdf.inputs["Roughness"].default_value = 0.22
    bsdf.inputs["Anisotropic"].default_value = 0.92
    bsdf.inputs["Anisotropic Rotation"].default_value = 0.0
    tangent = nt.nodes.new("ShaderNodeTangent")
    tangent.direction_type = "RADIAL"
    tangent.axis = "Y"
    nt.links.new(tangent.outputs["Tangent"], bsdf.inputs["Tangent"])
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(sep.outputs["X"], comb.inputs["X"])
    nt.links.new(sep.outputs["Z"], comb.inputs["Y"])
    vec_len = nt.nodes.new("ShaderNodeVectorMath")
    vec_len.operation = "LENGTH"
    nt.links.new(comb.outputs["Vector"], vec_len.inputs[0])
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.wave_type = "BANDS"
    wave.inputs["Scale"].default_value = 220.0
    wave.inputs["Distortion"].default_value = 0.15
    nt.links.new(vec_len.outputs["Value"], wave.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.045
    bump.inputs["Distance"].default_value = 0.0001
    nt.links.new(wave.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    mats["spun_alu"] = mat_spun

    # 8. Champagne / Warm Brushed Titanium (VU meter lower nameplate behind 3D logo)
    mats["champagne"] = make_brushed_aluminum(
        "Mat_Champagne", base_col=(0.27, 0.245, 0.205, 1.0), metallic=0.86,
        rough_lo=0.24, rough_hi=0.38, vertical=False, silk_img=None,
        bump_str=0.07, scale=(6.0, 22.0, 1.0)
    )

    # 9. VU Scale Plate (matte warm ivory card with incandescent glow when backlit)
    mat_vu = bpy.data.materials.new("Mat_VUScale")
    mat_vu.use_nodes = True
    nt = mat_vu.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    tex_vu = nt.nodes.new("ShaderNodeTexImage")
    tex_vu.image = vu_plate_img
    nt.links.new(tex_vu.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.85
    bsdf.inputs["Specular IOR Level"].default_value = 0.08
    mix_emit = nt.nodes.new("ShaderNodeMix")
    mix_emit.data_type = "RGBA"
    mix_emit.blend_type = "MULTIPLY"
    mix_emit.inputs["Factor"].default_value = 1.0
    mix_emit.inputs["B"].default_value = (1.0, 0.78, 0.44, 1.0)
    nt.links.new(tex_vu.outputs["Color"], mix_emit.inputs["A"])
    nt.links.new(mix_emit.outputs["Result"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 0.0  # toggled for vu_lit
    mats["vu_scale"] = mat_vu

    # 10. Architectural Clear Glass (camera-ray specular reflection, 100% transparent to shadow/GI rays = ZERO noise!)
    mat_glass = bpy.data.materials.new("Mat_Glass")
    mat_glass.use_nodes = True
    nt = mat_glass.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix_sh = nt.nodes.new("ShaderNodeMixShader")
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    glossy = nt.nodes.new("ShaderNodeBsdfGlossy")
    glossy.inputs["Color"].default_value = (0.94, 0.96, 1.0, 1.0)
    glossy.inputs["Roughness"].default_value = 0.03
    fresnel = nt.nodes.new("ShaderNodeLayerWeight")
    fresnel.inputs["Blend"].default_value = 0.055
    lp = nt.nodes.new("ShaderNodeLightPath")
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(fresnel.outputs["Fresnel"], mul.inputs[0])
    nt.links.new(lp.outputs["Is Camera Ray"], mul.inputs[1])
    nt.links.new(mul.outputs["Value"], mix_sh.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix_sh.inputs[1])
    nt.links.new(glossy.outputs["BSDF"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])
    mats["glass"] = mat_glass

    # 11. Matte dark recess / cavity black
    mat_recess = bpy.data.materials.new("Mat_RecessDark")
    mat_recess.use_nodes = True
    bsdf = mat_recess.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.007, 0.008, 0.010, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.1
    bsdf.inputs["Roughness"].default_value = 0.72
    mats["recess_dark"] = mat_recess

    # 12. Glossy jet-black plastic (spindles, piano key lower bodies, reset button, jack barrels)
    mat_black_gloss = bpy.data.materials.new("Mat_BlackGloss")
    mat_black_gloss.use_nodes = True
    bsdf = mat_black_gloss.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.008, 0.009, 0.011, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = 0.14
    bsdf.inputs["Coat Weight"].default_value = 0.55
    bsdf.inputs["Coat Roughness"].default_value = 0.07
    mats["black_gloss"] = mat_black_gloss

    # 13. Dark satin gunmetal (cassette bay center head plate, jack rims, chassis box)
    mat_gunmetal = bpy.data.materials.new("Mat_Gunmetal")
    mat_gunmetal.use_nodes = True
    bsdf = mat_gunmetal.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.075, 0.080, 0.088, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.70
    bsdf.inputs["Roughness"].default_value = 0.38
    mats["gunmetal"] = mat_gunmetal

    # 14. Matte rubber (feet & baseplate)
    mat_rubber = bpy.data.materials.new("Mat_Rubber")
    mat_rubber.use_nodes = True
    bsdf = mat_rubber.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.014, 0.014, 0.016, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.76
    bsdf.inputs["Specular IOR Level"].default_value = 0.22
    mats["rubber"] = mat_rubber

    # 15. Piano Key Accent Stripes (STOP = slate blue, PAUSE = amber yellow)
    mat_blue = bpy.data.materials.new("Mat_AccentBlue")
    mat_blue.use_nodes = True
    bsdf = mat_blue.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.07, 0.19, 0.36, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.3
    bsdf.inputs["Roughness"].default_value = 0.24
    mats["accent_blue"] = mat_blue

    mat_amber = bpy.data.materials.new("Mat_AccentAmber")
    mat_amber.use_nodes = True
    bsdf = mat_amber.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.85, 0.52, 0.03, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.2
    bsdf.inputs["Roughness"].default_value = 0.22
    mats["accent_amber"] = mat_amber

    # 16. VU Needle matte black
    mat_needle = bpy.data.materials.new("Mat_Needle")
    mat_needle.use_nodes = True
    bsdf = mat_needle.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.008, 0.008, 0.010, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.35
    mats["needle"] = mat_needle

    # 17. Cassette shell & label materials (NORM, Fe-Cr, CrO2)
    shell_colors = {
        "norm": (0.12, 0.115, 0.11, 1.0),
        "fecr": (0.15, 0.11, 0.08, 1.0),
        "cro2": (0.055, 0.06, 0.072, 1.0),
    }
    for tkey, scol in shell_colors.items():
        ms = bpy.data.materials.new(f"Mat_CassetteShell_{tkey}")
        ms.use_nodes = True
        b = ms.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = scol
        b.inputs["Roughness"].default_value = 0.34
        b.inputs["Coat Weight"].default_value = 0.2
        mats[f"cassette_shell_{tkey}"] = ms

        ml = bpy.data.materials.new(f"Mat_CassetteLabel_{tkey}")
        ml.use_nodes = True
        nt = ml.node_tree
        b = nt.nodes["Principled BSDF"]
        ti = nt.nodes.new("ShaderNodeTexImage")
        ti.image = load_image_safe(f"cassette_label_{tkey}.png", "sRGB")
        nt.links.new(ti.outputs["Color"], b.inputs["Base Color"])
        b.inputs["Roughness"].default_value = 0.62
        mats[f"cassette_label_{tkey}"] = ml

    return mats


# ---------------------------------------------------------------------------
# GEOMETRY BUILDERS
# ---------------------------------------------------------------------------

def build_faceplate_and_chassis(mats, col):
    """Build the solid 6mm brushed aluminum faceplate with true 3D cutouts + rear box + feet."""
    # Base slab: Y from 0 to +FACE_T
    face = create_box("Faceplate", -W / 2, W / 2, 0.0, FACE_T, -H / 2, H / 2,
                      col, mat=mats["faceplate"], bevel=0.0, segments=1)

    # Exact rectangular & cylindrical cutouts
    cutters = []
    cut_col = get_or_create_collection("_Cutters")

    def add_rect_cut(name, u0, u1, v0, v1):
        c = create_box(name, ux(u0), ux(u1), -0.005, FACE_T + 0.005, vz(v1), vz(v0),
                       cut_col, bevel=0.0)
        cutters.append(c)

    def add_cyl_cut(name, u_c, v_c, rad):
        c = create_cylinder_y(name, ux(u_c), FACE_T * 0.5, vz(v_c), rad, FACE_T + 0.012,
                              cut_col, verts=48, bevel=0.0)
        cutters.append(c)

    add_rect_cut("Cut_Power", 4.15, 8.45, 22.8, 36.2)
    add_cyl_cut("Cut_Headphones", 6.3, 75.5, 0.0068)
    add_rect_cut("Cut_CassetteBay", 12.5, 44.8, 8.4, 68.6)
    add_rect_cut("Cut_PianoKeys", 11.0, 45.9, 77.6, 89.7)
    add_rect_cut("Cut_Counter", 47.4, 52.1, 20.0, 25.5)
    add_cyl_cut("Cut_CounterReset", 54.4, 19.3, 0.0038)
    add_rect_cut("Cut_VU", 59.6, 94.2, 7.4, 50.6)
    add_rect_cut("Cut_Dolby", 56.4, 58.9, 67.5, 85.5)
    add_rect_cut("Cut_TapeSelect", 62.6, 65.0, 62.0, 84.8)
    add_cyl_cut("Cut_MicL", 89.2, 74.2, 0.0068)
    add_cyl_cut("Cut_MicR", 93.7, 74.2, 0.0068)

    bpy.context.view_layer.update()
    for c in cutters:
        mod = face.modifiers.new(f"Bool_{c.name}", "BOOLEAN")
        mod.operation = "DIFFERENCE"
        mod.solver = "EXACT"
        mod.object = c

    # Apply all booleans so we can assign exact planar UVs cleanly
    depsgraph = bpy.context.evaluated_depsgraph_get()
    eval_obj = face.evaluated_get(depsgraph)
    new_mesh = bpy.data.meshes.new_from_object(eval_obj)
    face.modifiers.clear()
    old_mesh = face.data
    face.data = new_mesh
    bpy.data.meshes.remove(old_mesh)

    # Remove temporary cutters
    for c in cutters:
        bpy.data.objects.remove(c, do_unlink=True)
    bpy.data.collections.remove(cut_col)

    # Keep faceplate optically flat (flat shading on flat slab = zero normal artifacts!)
    for poly in face.data.polygons:
        poly.use_smooth = False

    # Assign exact planar UV across the full faceplate [0..1] x [0..1]
    apply_planar_xz_uv(face, -W / 2, W / 2, -H / 2, H / 2)

    # Subtle chamfered outer perimeter silver trim strips (catches crisp studio edge rim)
    edge_t = 0.0012
    create_box("Face_EdgeTop", -W / 2, W / 2, -0.0003, FACE_T, H / 2 - edge_t, H / 2 + 0.0002,
               col, mat=mats["satin_silver"], bevel=0.0004, segments=2)
    create_box("Face_EdgeBot", -W / 2, W / 2, -0.0003, FACE_T, -H / 2 - 0.0002, -H / 2 + edge_t,
               col, mat=mats["satin_silver"], bevel=0.0004, segments=2)
    create_box("Face_EdgeLeft", -W / 2 - 0.0002, -W / 2 + edge_t, -0.0003, FACE_T, -H / 2, H / 2,
               col, mat=mats["satin_silver"], bevel=0.0004, segments=2)
    create_box("Face_EdgeRight", W / 2 - edge_t, W / 2 + 0.0002, -0.0003, FACE_T, -H / 2, H / 2,
               col, mat=mats["satin_silver"], bevel=0.0004, segments=2)

    # Main dark steel rear chassis box behind faceplate (starts behind deep cutouts)
    create_box("Chassis_RearBox", -W / 2 + 0.002, W / 2 - 0.002, 0.032, 0.220,
               -H / 2 + 0.002, H / 2 - 0.002, col, mat=mats["gunmetal"], bevel=0.001)
    # Dark light-seal backing wall behind faceplate cutouts (with recesses built separately)
    create_box("Chassis_TopShell", -W / 2 + 0.001, W / 2 - 0.001, FACE_T, 0.220,
               H / 2 - 0.004, H / 2, col, mat=mats["gunmetal"], bevel=0.0005)
    create_box("Chassis_BotShell", -W / 2 + 0.001, W / 2 - 0.001, FACE_T, 0.220,
               -H / 2, -H / 2 + 0.004, col, mat=mats["gunmetal"], bevel=0.0005)
    create_box("Chassis_LeftShell", -W / 2, -W / 2 + 0.004, FACE_T, 0.220,
               -H / 2, H / 2, col, mat=mats["gunmetal"], bevel=0.0005)
    create_box("Chassis_RightShell", W / 2 - 0.004, W / 2, FACE_T, 0.220,
               -H / 2, H / 2, col, mat=mats["gunmetal"], bevel=0.0005)

    # Bottom recessed black sub-base skirt & two vintage rubber feet
    foot_h = vh(5.6)
    z_bot = -H / 2
    create_box("Chassis_SubBase", ux(15.5), ux(86.0), 0.008, 0.190,
               z_bot - foot_h * 0.86, z_bot, col, mat=mats["rubber"], bevel=0.0012)

    for fname, u_foot in [("Foot_Left", 10.6), ("Foot_Right", 89.4)]:
        mesh = bpy.data.meshes.new(fname)
        bm = bmesh.new()
        bmesh.ops.create_cone(
            bm, cap_ends=True, cap_tris=False, segments=48,
            radius1=0.0135, radius2=0.0155, depth=foot_h
        )
        bm.to_mesh(mesh)
        bm.free()
        fobj = bpy.data.objects.new(fname, mesh)
        fobj.location = (ux(u_foot), 0.032, z_bot - foot_h * 0.5)
        link_obj(fobj, col)
        fobj.data.materials.append(mats["rubber"])
        set_smooth_with_bevel(fobj, bevel_width=0.0012, segments=2)

    return face


def build_power_button(mats, col):
    """Build POWER rectangular brushed-aluminum push button + dark recessed surround."""
    # Recessed dark bezel box lining the cutout
    create_box("Power_Housing", ux(4.1), ux(8.5), 0.0005, 0.022, vz(36.3), vz(22.7),
               col, mat=mats["recess_dark"], bevel=0.0002)
    # Dark inner trim collar right around button opening
    create_box("Power_CollarTop", ux(4.15), ux(8.45), -0.0004, 0.004, vz(23.5), vz(22.8),
               col, mat=mats["black_gloss"], bevel=0.0002)
    create_box("Power_CollarBot", ux(4.15), ux(8.45), -0.0004, 0.004, vz(36.2), vz(35.4),
               col, mat=mats["black_gloss"], bevel=0.0002)

    # Moving brushed-aluminum rectangular button cap
    btn = create_box("Power_Button", ux(4.5), ux(8.1), -0.0105, 0.008, vz(35.2), vz(23.7),
                     col, mat=mats["alu_vert"], bevel=0.0009, segments=3)
    return btn


def build_phone_jack(name: str, u_c: float, v_c: float, mats, col):
    """Build photorealistic 1/4-inch stereo phone jack (Headphones / Mic L / Mic R)."""
    cx, cz = ux(u_c), vz(v_c)
    # Outer dark gunmetal collar bevel
    create_cylinder_y(f"{name}_Collar", cx, -0.0014, cz, 0.0074, 0.004,
                      col, mat=mats["gunmetal"], verts=48, bevel=0.0006)
    # Chrome hex/round inner bushing ring
    create_cylinder_y(f"{name}_ChromeRing", cx, -0.0020, cz, 0.0056, 0.003,
                      col, mat=mats["chrome"], verts=48, bevel=0.0004)
    # Deep black inner jack bore (recessed)
    create_cylinder_y(f"{name}_Hole", cx, 0.003, cz, 0.0036, 0.015,
                      col, mat=mats["recess_dark"], verts=36, bevel=0.0)
    # Shiny chrome lip ring around bore
    mesh = bpy.data.meshes.new(f"{name}_Lip")
    bm = bmesh.new()
    # Thin hollow ring (outer 0.0046, inner 0.0035)
    segs = 48
    r_out, r_in = 0.0048, 0.0035
    y_f, y_b = -0.0036, -0.0018
    for i in range(segs):
        a0 = 2 * math.pi * i / segs
        a1 = 2 * math.pi * ((i + 1) % segs) / segs
        v0 = bm.verts.new((r_out * math.cos(a0), y_f, r_out * math.sin(a0)))
        v1 = bm.verts.new((r_out * math.cos(a1), y_f, r_out * math.sin(a1)))
        v2 = bm.verts.new((r_in * math.cos(a1), y_f, r_in * math.sin(a1)))
        v3 = bm.verts.new((r_in * math.cos(a0), y_f, r_in * math.sin(a0)))
        bm.faces.new((v0, v1, v2, v3))
        v4 = bm.verts.new((r_in * math.cos(a0), y_b, r_in * math.sin(a0)))
        v5 = bm.verts.new((r_in * math.cos(a1), y_b, r_in * math.sin(a1)))
        bm.faces.new((v3, v2, v5, v4))
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.to_mesh(mesh)
    bm.free()
    lip = bpy.data.objects.new(f"{name}_Lip", mesh)
    lip.location = (cx, 0.0, cz)
    link_obj(lip, col)
    lip.data.materials.append(mats["chrome"])
    set_smooth_with_bevel(lip, bevel_width=0.0002, segments=2)


def build_spindle(name: str, cx: float, cz: float, y_base: float, mats, col):
    """Build detailed 6-toothed glossy black + silver center cassette drive spindle."""
    parent = bpy.data.objects.new(name, None)
    parent.location = (cx, y_base, cz)
    link_obj(parent, col)

    # Outer glossy black base disc
    disc = create_cylinder_y(f"{name}_Disc", 0.0, 0.0, 0.0, 0.0088, 0.0032,
                             col, mat=mats["black_gloss"], verts=48, bevel=0.0005)
    disc.parent = parent

    # Inner stepped collar
    hub = create_cylinder_y(f"{name}_Hub", 0.0, -0.0025, 0.0, 0.0052, 0.0055,
                            col, mat=mats["black_gloss"], verts=36, bevel=0.0003)
    hub.parent = parent

    # 6 radial drive spline teeth around the hub
    for i in range(6):
        ang = math.radians(i * 60.0 + 15.0)
        tx = math.cos(ang) * 0.0056
        tz = math.sin(ang) * 0.0056
        tooth = create_box(f"{name}_Tooth_{i}", -0.0011, 0.0011, -0.0052, -0.0005,
                           -0.0007, 0.0007, col, mat=mats["black_gloss"], bevel=0.00015)
        tooth.location = (tx, -0.0028, tz)
        tooth.rotation_euler = (0.0, -ang, 0.0)
        tooth.parent = parent

    # Metallic silver center spindle capstan pin
    pin = create_cylinder_y(f"{name}_Pin", 0.0, -0.0048, 0.0, 0.0019, 0.0045,
                            col, mat=mats["chrome"], verts=24, bevel=0.0003)
    pin.parent = parent
    return parent


def build_cassette_bay_and_door(mats, col):
    """
    Build the deep cassette bay interior, brushed metal backplate, two spoked
    spindles, hinged brushed-aluminum door with window + thumb retainers +
    AUTO SHUT OFF lip, and toggleable 3D vintage cassettes.
    """
    # Deep recessed bay walls (behind faceplate cutout u=12.5..44.8, v=8.4..68.6)
    y_back = 0.025
    create_box("Bay_Backplate", ux(12.2), ux(45.1), y_back, y_back + 0.004, vz(69.0), vz(8.0),
               col, mat=mats["alu_horiz"], bevel=0.0)
    # Subtle embossed horizontal ridge across the aluminum backplate at v=45.5
    create_box("Bay_BackRidge", ux(16.5), ux(40.8), y_back - 0.0016, y_back + 0.0005,
               vz(46.8), vz(44.2), col, mat=mats["alu_horiz"], bevel=0.0004)
    # Dark interior bay walls (top, bottom, left, right)
    create_box("Bay_WallTop", ux(12.2), ux(45.1), 0.002, y_back + 0.002, vz(15.2), vz(8.0),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Bay_WallBot", ux(12.2), ux(45.1), 0.002, y_back + 0.002, vz(69.0), vz(51.5),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Bay_WallLeft", ux(12.2), ux(17.2), 0.002, y_back + 0.002, vz(69.0), vz(8.0),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Bay_WallRight", ux(40.1), ux(45.1), 0.002, y_back + 0.002, vz(69.0), vz(8.0),
               col, mat=mats["recess_dark"], bevel=0.0)
    # Dark left internal tape guide bracket/spring detail visible through left window edge
    create_box("Bay_GuideBracket", ux(17.1), ux(19.2), 0.009, y_back, vz(50.8), vz(15.2),
               col, mat=mats["gunmetal"], bevel=0.0004)
    create_box("Bay_GuideSlot", ux(17.6), ux(18.6), 0.007, 0.015, vz(44.0), vz(22.0),
               col, mat=mats["black_gloss"], bevel=0.0003)

    # Dark gray recessed center plate between left & right spindles
    create_box("Bay_CenterPlate", ux(27.0), ux(32.6), y_back - 0.0014, y_back + 0.001,
               vz(37.4), vz(28.4), col, mat=mats["gunmetal"], bevel=0.0003)
    # Small dark circular positioning pins beside spindles
    create_cylinder_y("Bay_PinL", ux(24.8), y_back - 0.003, vz(33.0), 0.0094, 0.0015,
                      col, mat=mats["recess_dark"], verts=48, bevel=0.0002)
    create_cylinder_y("Bay_PinR", ux(34.8), y_back - 0.003, vz(33.0), 0.0094, 0.0015,
                      col, mat=mats["recess_dark"], verts=48, bevel=0.0002)

    # Left & Right 6-toothed spindles
    spindle_l = build_spindle("Spindle_Left", ux(24.8), vz(33.0), y_back - 0.0045, mats, col)
    spindle_r = build_spindle("Spindle_Right", ux(34.8), vz(33.0), y_back - 0.0045, mats, col)

    # --- HINGED CASSETTE DOOR ASSEMBLY ---
    door_pivot = bpy.data.objects.new("CassetteDoor_Pivot", None)
    door_pivot.location = (ux(28.6), 0.0, vz(68.4))
    link_obj(door_pivot, col)

    def door_box(name, u0, u1, y0, y1, v0, v1, mat, bevel=0.0005):
        obj = create_box(name, ux(u0) - door_pivot.location.x, ux(u1) - door_pivot.location.x,
                         y0, y1, vz(v1) - door_pivot.location.z, vz(v0) - door_pivot.location.z,
                         col, mat=mat, bevel=bevel)
        obj.parent = door_pivot
        return obj

    # Dark outer perimeter shadow channel lining the cassette bay cutout
    create_box("Door_ChannelTop", ux(12.5), ux(44.8), 0.0002, 0.008, vz(9.6), vz(8.4),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Door_ChannelLeft", ux(12.5), ux(13.0), 0.0002, 0.008, vz(68.6), vz(8.4),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Door_ChannelRight", ux(44.3), ux(44.8), 0.0002, 0.008, vz(68.6), vz(8.4),
               col, mat=mats["recess_dark"], bevel=0.0)

    # Upper U-shaped brushed aluminum door frame around cassette viewing window
    # Window opening: u=17.0..40.3, v=14.9..51.5
    door_box("Door_FrameTop", 12.9, 44.35, -0.0018, 0.0038, 9.5, 14.9, mats["alu_horiz"], bevel=0.0006)
    door_box("Door_FrameLeft", 12.9, 17.0, -0.0018, 0.0038, 14.7, 51.9, mats["alu_horiz"], bevel=0.0006)
    door_box("Door_FrameRight", 40.3, 44.35, -0.0018, 0.0038, 14.7, 51.9, mats["alu_horiz"], bevel=0.0006)

    # Inner dark anodized bevel frame lining the rectangular viewing window
    door_box("Door_WinTrimTop", 16.8, 40.5, -0.0010, 0.0055, 14.8, 15.5, mats["black_gloss"], bevel=0.0002)
    door_box("Door_WinTrimLeft", 16.8, 17.3, -0.0010, 0.0055, 15.0, 51.8, mats["black_gloss"], bevel=0.0002)
    door_box("Door_WinTrimRight", 40.0, 40.5, -0.0010, 0.0055, 15.0, 51.8, mats["black_gloss"], bevel=0.0002)

    # Clear protective cassette window pane
    door_box("Door_WindowGlass", 17.1, 40.2, 0.0008, 0.0020, 15.1, 51.6, mats["glass"], bevel=0.0)

    # Two circular machined spun-aluminum thumbscrew retainers on left & right frame
    for rname, ru in [("Door_RetainerL", 14.55), ("Door_RetainerR", 42.15)]:
        rx = ux(ru) - door_pivot.location.x
        rz = vz(34.4) - door_pivot.location.z
        # Outer dark shadow recess ring
        r_ring = create_cylinder_y(f"{rname}_Base", rx, -0.0022, rz, 0.0068, 0.0025,
                                   col, mat=mats["gunmetal"], verts=48, bevel=0.0003)
        r_ring.parent = door_pivot
        # Spun aluminum button cap
        r_cap = create_cylinder_y(f"{rname}_Cap", rx, -0.0042, rz, 0.0061, 0.0038,
                                  col, mat=mats["spun_alu"], verts=48, bevel=0.0007)
        r_cap.parent = door_pivot

    # Lower solid brushed-aluminum door lip panel ("AUTO SHUT OFF")
    lower = door_box("Door_LowerPanel", 12.45, 44.55, -0.0044, 0.0035, 51.9, 68.4,
                     mats["door_lower"], bevel=0.0008)
    # Planar UV directly on local bounds of lower panel so AUTO SHUT OFF sits dead center
    mesh = lower.data
    if not mesh.uv_layers:
        mesh.uv_layers.new(name="UVMap")
    uv_layer = mesh.uv_layers.active.data
    xs = [v.co.x for v in mesh.vertices]
    zs = [v.co.z for v in mesh.vertices]
    xmin, xmax = min(xs), max(xs)
    zmin, zmax = min(zs), max(zs)
    for poly in mesh.polygons:
        for li in poly.loop_indices:
            co = mesh.vertices[mesh.loops[li].vertex_index].co
            uv_layer[li].uv = ((co.x - xmin) / max(1e-6, xmax - xmin),
                               (co.z - zmin) / max(1e-6, zmax - zmin))

    # --- 3D VINTAGE AUDIO CASSETTE (hidden by default, shown for cassette overlays) ---
    cass_col = get_or_create_collection("CassetteTape", col)
    cass_objs = build_3d_cassette(mats, cass_col)

    return door_pivot, spindle_l, spindle_r, cass_objs


def build_3d_cassette(mats, col):
    """
    Build a detailed 3D Compact Cassette seated behind the cassette window.
    Leaves the center reel window transparent so live animated spools show through.
    """
    cx = ux(29.8)
    cz = vz(33.0)
    cw = 0.098  # ~100 mm standard Compact Cassette width (fits cleanly inside bay)
    ch = 0.062  # ~63 mm height
    y_front = 0.0075
    y_back = 0.0165

    # Shell built from 4 framing bars around the transparent reel viewing window
    # Reel window covers [u=22.4..37.2, v=26.5..39.5]
    wx0, wx1 = ux(22.2), ux(37.4)
    wz0, wz1 = vz(39.4), vz(26.6)
    x0, x1 = cx - cw * 0.5, cx + cw * 0.5
    z0, z1 = cz - ch * 0.5, cz + ch * 0.5

    parts = []
    # 4 shell sections around center window
    parts.append(create_box("Cass_ShellTop", x0, x1, y_front, y_back, wz1, z1,
                            col, mat=mats["cassette_shell_norm"], bevel=0.0005))
    parts.append(create_box("Cass_ShellBot", x0, x1, y_front, y_back, z0, wz0,
                            col, mat=mats["cassette_shell_norm"], bevel=0.0005))
    parts.append(create_box("Cass_ShellLeft", x0, wx0, y_front, y_back, wz0, wz1,
                            col, mat=mats["cassette_shell_norm"], bevel=0.0005))
    parts.append(create_box("Cass_ShellRight", wx1, x1, y_front, y_back, wz0, wz1,
                            col, mat=mats["cassette_shell_norm"], bevel=0.0005))

    # Printed paper label panels (top, bottom, left, right strips around reel window)
    lx0, lx1 = x0 + 0.004, x1 - 0.004
    lz0, lz1 = z0 + 0.008, z1 - 0.004
    ly = y_front - 0.00025
    label_parts = [
        create_box("Cass_LabTop", lx0, lx1, ly - 0.0002, ly, wz1 + 0.001, lz1,
                   col, mat=mats["cassette_label_norm"], bevel=0.0),
        create_box("Cass_LabBot", lx0, lx1, ly - 0.0002, ly, lz0, wz0 - 0.001,
                   col, mat=mats["cassette_label_norm"], bevel=0.0),
        create_box("Cass_LabLeft", lx0, wx0 - 0.001, ly - 0.0002, ly, wz0 - 0.001, wz1 + 0.001,
                   col, mat=mats["cassette_label_norm"], bevel=0.0),
        create_box("Cass_LabRight", wx1 + 0.001, lx1, ly - 0.0002, ly, wz0 - 0.001, wz1 + 0.001,
                   col, mat=mats["cassette_label_norm"], bevel=0.0),
    ]
    bpy.context.view_layer.update()
    for lp in label_parts:
        apply_planar_xz_uv(lp, lx0, lx1, lz0, lz1)
        parts.append(lp)

    # Molded lower trapezoid bulge (head bridge on standard cassette)
    parts.append(create_box("Cass_HeadBulge", cx - 0.032, cx + 0.032, y_front - 0.0012, y_back,
                            z0, z0 + 0.009, col, mat=mats["cassette_shell_norm"], bevel=0.0005))

    # 4 tiny corner screws
    for idx, (sx, sz) in enumerate([(x0 + 0.003, z1 - 0.003), (x1 - 0.003, z1 - 0.003),
                                    (x0 + 0.003, z0 + 0.003), (x1 - 0.003, z0 + 0.003)]):
        parts.append(create_cylinder_y(f"Cass_Screw_{idx}", sx, y_front - 0.0002, sz,
                                       0.0013, 0.0008, col, mat=mats["chrome"], verts=16, bevel=0.0001))

    # Subtle clear window rim around cassette reel cutout
    parts.append(create_box("Cass_WinRimTop", wx0, wx1, y_front - 0.0003, y_front + 0.001,
                            wz1 - 0.0008, wz1 + 0.0006, col, mat=mats["black_gloss"], bevel=0.0001))
    parts.append(create_box("Cass_WinRimBot", wx0, wx1, y_front - 0.0003, y_front + 0.001,
                            wz0 - 0.0006, wz0 + 0.0008, col, mat=mats["black_gloss"], bevel=0.0001))

    # Start hidden (shown when rendering cassette_norm / fecr / cro2)
    for p in parts:
        p.hide_render = True
        p.hide_viewport = True

    return {"all": parts, "shells": parts[:4] + [parts[8]], "labels": label_parts}


def build_piano_keys(mats, col):
    """
    Build the recessed black transport key bay and 7 classic Sony TC-U2
    tapered silver/black piano-key levers (STOP=blue stripe, PAUSE=amber stripe).
    """
    # Deep dark recessed bay behind keys
    create_box("Keys_BackWall", ux(10.8), ux(46.2), 0.024, 0.028, vz(90.0), vz(77.3),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Keys_TopWall", ux(10.8), ux(46.2), 0.001, 0.026, vz(78.2), vz(77.3),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Keys_BotWall", ux(10.8), ux(46.2), 0.001, 0.026, vz(90.0), vz(89.1),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Keys_LeftWall", ux(10.8), ux(11.3), 0.001, 0.026, vz(90.0), vz(77.3),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("Keys_RightWall", ux(45.6), ux(46.2), 0.001, 0.026, vz(90.0), vz(77.3),
               col, mat=mats["recess_dark"], bevel=0.0)

    # 7 keys across u = 11.4 .. 45.6 (each center aligned under its icon!)
    key_names = ["eject", "rew", "stop", "play", "ff", "rec", "pause"]
    key_u_ranges = [
        (11.35, 16.05),  # Eject
        (16.30, 21.15),  # Rew
        (21.40, 26.25),  # Stop (blue accent)
        (26.50, 31.35),  # Play
        (31.60, 36.45),  # FF
        (36.70, 40.95),  # Rec
        (41.20, 45.55),  # Pause (amber accent)
    ]

    key_pivots = []
    for idx, (kname, (u0, u1)) in enumerate(zip(key_names, key_u_ranges)):
        x0, x1 = ux(u0), ux(u1)
        cx = (x0 + x1) * 0.5
        kw = x1 - x0

        # Pivot sits inside the chassis cavity so pressing tilts the key realistically downward
        piv = bpy.data.objects.new(f"PianoKey_{idx}_{kname}", None)
        piv.location = (cx, 0.018, vz(82.0))
        link_obj(piv, col)

        # Build compound tapered piano key relative to pivot (0, 0, 0)
        # Top silver sloping cap: back at (y=0.0, z=+0.0055), front nose at (y=-0.041, z=-0.0022)
        cap_mesh = bpy.data.meshes.new(f"KeyCap_{idx}")
        bm = bmesh.new()
        hw = kw * 0.5
        # Slightly wider flange at the very front lip for authentic mechanical look
        y_back = -0.002
        y_front = -0.0405
        z_top_back = 0.0052
        z_top_front = -0.0012
        z_lip_bot = -0.0044

        verts_spec = [
            (-hw, y_back, z_top_back),   # 0 back top L
            (hw,  y_back, z_top_back),   # 1 back top R
            (hw,  y_front, z_top_front), # 2 front top R
            (-hw, y_front, z_top_front), # 3 front top L
            (-hw, y_back, z_lip_bot + 0.003),  # 4 back bot L
            (hw,  y_back, z_lip_bot + 0.003),  # 5 back bot R
            (hw,  y_front, z_lip_bot),   # 6 front bot R
            (-hw, y_front, z_lip_bot),   # 7 front bot L
        ]
        v = [bm.verts.new(p) for p in verts_spec]
        bm.faces.new((v[0], v[1], v[2], v[3]))  # top sloped metallic surface
        bm.faces.new((v[3], v[2], v[6], v[7]))  # front nose vertical edge
        bm.faces.new((v[4], v[7], v[6], v[5]))  # bottom of cap
        bm.faces.new((v[0], v[3], v[7], v[4]))  # left side
        bm.faces.new((v[1], v[5], v[6], v[2]))  # right side
        bm.faces.new((v[0], v[4], v[5], v[1]))  # rear
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(cap_mesh)
        bm.free()

        cap_obj = bpy.data.objects.new(f"KeyCap_{idx}", cap_mesh)
        link_obj(cap_obj, col)
        cap_obj.data.materials.append(mats["satin_silver"])
        set_smooth_with_bevel(cap_obj, bevel_width=0.0005, segments=2)
        cap_obj.parent = piv

        # Front thin recessed color/metallic accent bar just below silver top lip
        accent_mat = mats["chrome"]
        if kname == "stop":
            accent_mat = mats["accent_blue"]
        elif kname == "pause":
            accent_mat = mats["accent_amber"]
        accent = create_box(f"KeyAccent_{idx}", -hw + 0.0003, hw - 0.0003,
                            y_front - 0.0003, y_front + 0.0025,
                            z_lip_bot - 0.0018, z_lip_bot + 0.0002,
                            col, mat=accent_mat, bevel=0.0002)
        accent.parent = piv

        # Lower glossy black molded key body under silver cap
        body = create_box(f"KeyBody_{idx}", -hw + 0.0004, hw - 0.0004,
                          y_front + 0.0012, y_back + 0.002,
                          z_lip_bot - 0.0080, z_lip_bot - 0.0014,
                          col, mat=mats["black_gloss"], bevel=0.0005)
        body.parent = piv

        key_pivots.append(piv)

    return key_pivots


def build_tape_counter(mats, col):
    """Build recessed 3-digit mechanical tape counter housing + black reset button."""
    # Dark outer frame
    create_box("Counter_Box", ux(47.2), ux(52.3), 0.001, 0.016, vz(25.7), vz(19.8),
               col, mat=mats["recess_dark"], bevel=0.0002)
    # 3 subtle black mechanical digit drums inside recess
    w_slot = (ux(51.9) - ux(47.6)) / 3.0
    for i in range(3):
        dx = ux(47.6) + w_slot * (i + 0.5)
        create_box(f"Counter_Drum_{i}", dx - w_slot * 0.43, dx + w_slot * 0.43,
                   0.0055, 0.013, vz(25.1), vz(20.4), col, mat=mats["black_gloss"], bevel=0.0004)
    # Thin chrome dividers between the 3 digit windows
    for i in (1, 2):
        div_x = ux(47.6) + w_slot * i
        create_box(f"Counter_Div_{i}", div_x - 0.0003, div_x + 0.0003,
                   0.004, 0.010, vz(25.2), vz(20.3), col, mat=mats["gunmetal"], bevel=0.0)
    # Recessed clear cover glass
    create_box("Counter_Glass", ux(47.45), ux(52.05), 0.0018, 0.0026, vz(25.4), vz(20.1),
               col, mat=mats["glass"], bevel=0.0)

    # Circular black glossy Reset Button
    reset_btn = create_cylinder_y("Counter_ResetBtn", ux(54.4), -0.0042, vz(19.3),
                                  0.0035, 0.012, col, mat=mats["black_gloss"], verts=32, bevel=0.0008)
    return reset_btn


def build_vu_meter_housing(mats, col, brand: str = "kazetofon"):
    """
    Build the iconic Sony TC-U2 protruding brushed-aluminum VU meter housing:
      - Thick protruding left & right vertical brushed-aluminum pillars
      - Top & bottom chrome trim rails
      - Deep dark recessed upper canopy
      - Dual analog VU dial plate (mapped with vu_scale_plate.png)
      - Warm brushed champagne-bronze lower nameplate
      - Raised 3D extruded chrome brand badge (KAZETOFON or SONY)
      - Clear protective front glass pane
      - Two warm tungsten incandescent VU backlight lamps
      - Optional 3D static needles (shown in hero renders, hidden in UI asset renders)
    """
    # Left & Right bold protruding vertical brushed-aluminum pillars
    create_box("VU_PillarLeft", ux(56.6), ux(60.4), -0.0145, 0.004, vz(52.8), vz(5.5),
               col, mat=mats["alu_vert"], bevel=0.0009, segments=3)
    create_box("VU_PillarRight", ux(93.3), ux(97.2), -0.0145, 0.004, vz(52.8), vz(5.5),
               col, mat=mats["alu_vert"], bevel=0.0009, segments=3)

    # Top & Bottom horizontal connecting silver trim rails
    create_box("VU_RailTop", ux(60.2), ux(93.5), -0.0065, 0.018, vz(8.8), vz(6.0),
               col, mat=mats["alu_horiz"], bevel=0.0006, segments=2)
    create_box("VU_RailBot", ux(60.2), ux(93.5), -0.0065, 0.018, vz(51.8), vz(49.6),
               col, mat=mats["alu_horiz"], bevel=0.0006, segments=2)

    # Deep dark recessed interior canopy ceiling & side walls
    create_box("VU_CanopyTop", ux(60.2), ux(93.5), -0.003, 0.019, vz(16.0), vz(8.7),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("VU_WallLeft", ux(59.8), ux(60.5), -0.003, 0.019, vz(49.8), vz(8.7),
               col, mat=mats["recess_dark"], bevel=0.0)
    create_box("VU_WallRight", ux(93.2), ux(93.9), -0.003, 0.019, vz(49.8), vz(8.7),
               col, mat=mats["recess_dark"], bevel=0.0)

    # VU Scale Plate (warm ivory printed dial card recessed at Y = +0.015)
    vu_x0, vu_x1 = ux(60.4), ux(93.3)
    vu_z0, vu_z1 = vz(37.4), vz(15.6)
    vu_plate = create_box("VU_ScalePlate", vu_x0, vu_x1, 0.015, 0.0175, vu_z0, vu_z1,
                          col, mat=mats["vu_scale"], bevel=0.0)
    bpy.context.view_layer.update()
    apply_planar_xz_uv(vu_plate, vu_x0, vu_x1, vu_z0, vu_z1)

    # Thin dark divider lip separating dial plate from lower champagne nameplate
    create_box("VU_MidLip", vu_x0, vu_x1, 0.0115, 0.016, vz(38.1), vz(37.2),
               col, mat=mats["recess_dark"], bevel=0.0002)

    # Lower Brushed Champagne / Bronze Nameplate
    champ = create_box("VU_ChampagnePlate", vu_x0, vu_x1, 0.0125, 0.016, vz(49.7), vz(37.9),
                       col, mat=mats["champagne"], bevel=0.0003)

    # 3D Extruded Chrome Brand Lettering centered on champagne plate!
    brand_text = "SONY" if brand == "sony" else "KAZETOFON"
    font_curve = bpy.data.curves.new(type="FONT", name="VU_BrandTextCurve")
    font_curve.body = brand_text
    font_curve.align_x = "CENTER"
    font_curve.align_y = "CENTER"
    font_curve.size = 0.0108 if brand == "sony" else 0.0094
    font_curve.space_character = 1.24 if brand == "sony" else 1.15
    font_curve.extrude = 0.0010
    font_curve.bevel_depth = 0.00025
    font_curve.bevel_resolution = 2
    if os.path.exists(FONT_SERIF_BOLD):
        font_curve.font = bpy.data.fonts.load(FONT_SERIF_BOLD)

    brand_obj = bpy.data.objects.new("VU_BrandBadge", font_curve)
    brand_obj.location = ((vu_x0 + vu_x1) * 0.5, 0.0114, vz(43.8))
    brand_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    link_obj(brand_obj, col)
    brand_obj.data.materials.append(mats["badge_silver"])

    # Clear Protective Front Glass Pane
    vu_glass = create_box("VU_Glass", vu_x0, vu_x1, -0.0022, -0.0010, vz(49.7), vz(8.8),
                          col, mat=mats["glass"], bevel=0.0)

    # Two Warm Tungsten Incandescent VU Backlight Lamps (tucked inside canopy)
    vu_lamps = []
    for lname, lu in [("VU_Lamp_L", 68.8), ("VU_Lamp_R", 84.8)]:
        ldata = bpy.data.lights.new(name=lname, type="AREA")
        ldata.energy = 0.0  # turned on dynamically for vu_lit / hero!
        ldata.color = (1.0, 0.78, 0.45)  # Warm vintage 2900K tungsten
        ldata.shape = "RECTANGLE"
        ldata.size = 0.045
        ldata.size_y = 0.006
        lobj = bpy.data.objects.new(lname, ldata)
        lobj.location = (ux(lu), 0.007, vz(14.0))
        # Aim downward and slightly back onto the VU dial plate
        lobj.rotation_euler = (math.radians(32.0), 0.0, 0.0)
        link_obj(lobj, col)
        vu_lamps.append(lobj)

    # Static 3D Needles (ONLY enabled for hero beauty renders, hidden for UI asset layers!)
    needles = []
    vu_w = vu_x1 - vu_x0
    vu_h = vu_z1 - vu_z0
    # Match exact pivot geometry from generate_textures.py:
    # pivots_x = [0.255, 0.745] of VU width, pivot_y = 1.22 below top (i.e. 0.22 below bottom)
    pivot_z = vu_z0 - vu_h * 0.22
    needle_len = vu_h * 0.94
    for nname, frac_x, rest_deg in [("VU_Needle_L", 0.255, -38.0), ("VU_Needle_R", 0.745, -38.0)]:
        px = vu_x0 + vu_w * frac_x
        n_piv = bpy.data.objects.new(nname, None)
        n_piv.location = (px, 0.0132, pivot_z)
        n_piv.rotation_euler = (0.0, math.radians(rest_deg), 0.0)
        link_obj(n_piv, col)
        needle_bar = create_box(f"{nname}_Bar", -0.00032, 0.00032, -0.0002, 0.0002,
                                0.0, needle_len, col, mat=mats["needle"], bevel=0.0)
        needle_bar.parent = n_piv
        needles.append((n_piv, needle_bar))

    vu_geom = {
        "x0": vu_x0, "x1": vu_x1, "z0": vu_z0, "z1": vu_z1,
        "pivot_l": Vector((vu_x0 + vu_w * 0.255, 0.0132, pivot_z)),
        "pivot_r": Vector((vu_x0 + vu_w * 0.745, 0.0132, pivot_z)),
        "needle_len": needle_len,
    }
    return vu_glass, vu_lamps, needles, vu_geom


def build_switches(mats, col):
    """Build DOLBY NR metal paddle toggle switch and TAPE SELECT 3-way slider lever."""
    # --- DOLBY NR TOGGLE SWITCH ---
    create_box("Dolby_Slot", ux(56.3), ux(59.0), 0.001, 0.016, vz(85.6), vz(67.4),
               col, mat=mats["recess_dark"], bevel=0.0)
    # Recessed brushed metal slot surround bezel
    create_box("Dolby_Backplate", ux(56.5), ux(58.8), 0.010, 0.015, vz(85.2), vz(67.8),
               col, mat=mats["gunmetal"], bevel=0.0)

    dolby_piv = bpy.data.objects.new("Dolby_Pivot", None)
    dolby_piv.location = (ux(57.65), 0.008, vz(76.6))
    link_obj(dolby_piv, col)

    # Chunky silver tapered paddle lever (Sony TC-U2 signature bat toggle!)
    paddle_mesh = bpy.data.meshes.new("Dolby_PaddleMesh")
    bm = bmesh.new()
    # Neck inside slot (narrow) widening smoothly to solid silver paddle nose
    verts = [
        (-0.0024, 0.001,  0.0022),  # 0 back top L
        ( 0.0024, 0.001,  0.0022),  # 1 back top R
        ( 0.0038, -0.025, 0.0028),  # 2 front top R
        (-0.0038, -0.025, 0.0028),  # 3 front top L
        (-0.0024, 0.001, -0.0022),  # 4 back bot L
        ( 0.0024, 0.001, -0.0022),  # 5 back bot R
        ( 0.0038, -0.025, -0.0030), # 6 front bot R
        (-0.0038, -0.025, -0.0030), # 7 front bot L
    ]
    v = [bm.verts.new(p) for p in verts]
    bm.faces.new((v[0], v[1], v[2], v[3]))
    bm.faces.new((v[3], v[2], v[6], v[7]))
    bm.faces.new((v[4], v[7], v[6], v[5]))
    bm.faces.new((v[0], v[3], v[7], v[4]))
    bm.faces.new((v[1], v[5], v[6], v[2]))
    bm.faces.new((v[0], v[4], v[5], v[1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(paddle_mesh)
    bm.free()

    dolby_paddle = bpy.data.objects.new("Dolby_Paddle", paddle_mesh)
    link_obj(dolby_paddle, col)
    dolby_paddle.data.materials.append(mats["satin_silver"])
    set_smooth_with_bevel(dolby_paddle, bevel_width=0.0005, segments=2)
    dolby_paddle.parent = dolby_piv
    # Default OFF = tilted down (+26 deg around +X moves -Y nose downward toward -Z!)
    dolby_piv.rotation_euler = (math.radians(26.0), 0.0, 0.0)

    # --- TAPE SELECT 3-WAY SLIDER LEVER ---
    create_box("TapeSel_Slot", ux(62.5), ux(65.1), 0.001, 0.016, vz(84.9), vz(61.9),
               col, mat=mats["recess_dark"], bevel=0.0)
    # Inner dark vertical slider track rail
    create_box("TapeSel_Track", ux(63.2), ux(64.4), 0.007, 0.014, vz(84.2), vz(62.6),
               col, mat=mats["black_gloss"], bevel=0.0)

    tape_piv = bpy.data.objects.new("TapeSelect_Lever", None)
    tape_piv.location = (ux(63.8), 0.0, vz(66.2))  # default NORM (top)
    link_obj(tape_piv, col)

    # Dark internal stem
    stem = create_box("TapeSel_Stem", -0.0024, 0.0024, -0.004, 0.010, -0.0024, 0.0024,
                      col, mat=mats["gunmetal"], bevel=0.0002)
    stem.parent = tape_piv
    # Chunky brushed silver horizontal paddle head
    head = create_box("TapeSel_Head", -0.0048, 0.0048, -0.0175, -0.002, -0.0038, 0.0038,
                      col, mat=mats["satin_silver"], bevel=0.0009, segments=3)
    head.parent = tape_piv

    return dolby_piv, tape_piv


def build_volume_knob(mats, col):
    """
    Build the centerpiece dual-concentric turned brushed-aluminum REC LEVEL /
    Master Volume knob with radial anisotropic sunburst shading & position notch.
    """
    kx, kz = ux(76.6), vz(74.0)

    # 1. Outer concentric collar ring (L<-C->R balance ring)
    outer_col = create_cylinder_y("Knob_OuterCollar", kx, -0.0048, kz, 0.0268, 0.0096,
                                  col, mat=mats["satin_silver"], verts=96, bevel=0.0010)
    # Dark shadow separation ring between outer collar and inner main knob
    create_cylinder_y("Knob_GapRing", kx, -0.0098, kz, 0.0222, 0.0024,
                      col, mat=mats["recess_dark"], verts=72, bevel=0.0)

    # 2. Rotating Inner Main Spun-Aluminum Knob
    knob_piv = bpy.data.objects.new("VolumeKnob_Pivot", None)
    knob_piv.location = (kx, 0.0, kz)
    link_obj(knob_piv, col)

    # Cylindrical skirt barrel (with subtle satin aluminum finish)
    barrel = create_cylinder_y("Knob_Barrel", 0.0, -0.0155, 0.0, 0.0212, 0.0165,
                               col, mat=mats["satin_silver"], verts=96, bevel=0.0012)
    barrel.parent = knob_piv

    # Front radial anisotropic sunburst turned-aluminum face cap!
    # NOTE: Front cap stays aligned in object space to keep radial anisotropic
    # sunburst highlight realistic while the indicator notch rotates!
    cap = create_cylinder_y("Knob_SpunFace", 0.0, -0.0238, 0.0, 0.0204, 0.0016,
                            col, mat=mats["spun_alu"], verts=96, bevel=0.0007)
    cap.parent = knob_piv

    # Bright polished chamfer ring around outer lip of knob face
    rim_mesh = bpy.data.meshes.new("Knob_ChromeRim")
    bm = bmesh.new()
    segs = 96
    r0, r1 = 0.0202, 0.0211
    y0, y1 = -0.0245, -0.0230
    for i in range(segs):
        a0 = 2 * math.pi * i / segs
        a1 = 2 * math.pi * ((i + 1) % segs) / segs
        v0 = bm.verts.new((r0 * math.cos(a0), y0, r0 * math.sin(a0)))
        v1 = bm.verts.new((r0 * math.cos(a1), y0, r0 * math.sin(a1)))
        v2 = bm.verts.new((r1 * math.cos(a1), y1, r1 * math.sin(a1)))
        v3 = bm.verts.new((r1 * math.cos(a0), y1, r1 * math.sin(a0)))
        bm.faces.new((v0, v1, v2, v3))
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.to_mesh(rim_mesh)
    bm.free()
    rim_obj = bpy.data.objects.new("Knob_ChromeRim", rim_mesh)
    link_obj(rim_obj, col)
    rim_obj.data.materials.append(mats["chrome"])
    for p in rim_obj.data.polygons:
        p.use_smooth = True
    rim_obj.parent = knob_piv

    # Machined black-inlaid position indicator groove near outer top rim (rotates with knob!)
    # At angle=0 (12 o'clock = value 5), sits straight up at +Z!
    notch = create_box("Knob_IndicatorNotch", -0.0009, 0.0009, -0.0249, -0.0225,
                       0.0135, 0.0203, col, mat=mats["black_gloss"], bevel=0.0002)
    notch.parent = knob_piv

    # Outer collar top notch pointer
    collar_notch = create_box("Knob_CollarNotch", -0.0011, 0.0011, -0.0102, -0.0085,
                              0.0225, 0.0265, col, mat=mats["black_gloss"], bevel=0.00015)
    collar_notch.parent = knob_piv

    return knob_piv


# ---------------------------------------------------------------------------
# STUDIO LIGHTING & CAMERA
# ---------------------------------------------------------------------------

def setup_studio_and_camera(col, transparent_bg: bool = False):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.015
    scene.cycles.sample_clamp_direct = 8.0
    scene.cycles.sample_clamp_indirect = 2.5
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 3
    scene.cycles.transmission_bounces = 2
    scene.cycles.transparent_max_bounces = 6
    scene.render.film_transparent = transparent_bg

    # AgX Filmic Color Management calibrated for crisp studio aluminum contrast
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Punchy"
    except Exception:
        scene.view_settings.look = "None"
    scene.view_settings.exposure = -0.14

    # Product-photography studio reflection tent: contrasting light/dark bands make brushed silver gleam!
    world = bpy.data.worlds.new("StudioWorld")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.18
    ramp.color_ramp.elements[0].color = (0.14, 0.145, 0.155, 1.0)
    ramp.color_ramp.elements[1].position = 0.80
    ramp.color_ramp.elements[1].color = (0.72, 0.73, 0.75, 1.0)
    e1 = ramp.color_ramp.elements.new(0.45)
    e1.color = (0.50, 0.51, 0.53, 1.0)
    e2 = ramp.color_ramp.elements.new(0.58)
    e2.color = (0.26, 0.27, 0.29, 1.0)
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])

    # Camera rays see crisp pure white backdrop (when opaque); metals reflect studio gradient flags
    lp = nt.nodes.new("ShaderNodeLightPath")
    bg_cam = nt.nodes.new("ShaderNodeBackground")
    bg_cam.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bg_cam.inputs["Strength"].default_value = 1.45
    bg.inputs["Strength"].default_value = 0.52
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    mix_sh = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix_sh.inputs["Fac"])
    nt.links.new(bg.outputs["Background"], mix_sh.inputs[1])
    nt.links.new(bg_cam.outputs["Background"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])

    def add_area_light(name, loc, target, energy, sx, sy, color=(1.0, 1.0, 1.0)):
        ldata = bpy.data.lights.new(name, type="AREA")
        ldata.energy = energy
        ldata.color = color
        ldata.shape = "RECTANGLE"
        ldata.size = sx
        ldata.size_y = sy
        lobj = bpy.data.objects.new(name, ldata)
        lobj.location = loc
        direction = Vector(target) - Vector(loc)
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        link_obj(lobj, col)
        return lobj

    # 1. Overhead studio softbox strip (sculpted bright top bevels + grounded downward shadows!)
    add_area_light("Light_TopSoftbox", (0.0, -0.34, 0.76), (0.0, 0.0, 0.0),
                   energy=22.0, sx=0.85, sy=0.26, color=(1.0, 0.995, 0.98))
    # 2. Left angled studio strip (rich diagonal spun-knob highlight & brushed grain sparkle!)
    add_area_light("Light_LeftFill", (-0.72, -0.78, 0.24), (0.0, 0.0, 0.0),
                   energy=14.0, sx=0.45, sy=0.50, color=(0.98, 0.99, 1.0))
    # 3. Right balanced soft reflector
    add_area_light("Light_RightFill", (0.74, -0.74, 0.14), (0.0, 0.0, 0.0),
                   energy=10.5, sx=0.42, sy=0.48, color=(1.0, 0.99, 0.96))
    # 4. Very subtle lower bounce card
    add_area_light("Light_LowFill", (0.0, -1.0, -0.34), (0.0, 0.0, 0.0),
                   energy=2.2, sx=0.80, sy=0.22, color=(0.98, 0.98, 1.0))

    # Ground shadow catcher plane right under the rubber feet
    foot_z = -H / 2 - vh(5.6)
    floor_mesh = bpy.data.meshes.new("StudioFloor")
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=2.0)
    bm.to_mesh(floor_mesh)
    bm.free()
    floor = bpy.data.objects.new("StudioFloor", floor_mesh)
    floor.location = (0.0, 0.05, foot_z)
    floor.is_shadow_catcher = True
    link_obj(floor, col)

    # Front-on Telephoto Studio Camera (150mm lens for authentic subtle 3D depth like the photo!)
    cam_data = bpy.data.cameras.new("FrontCamera")
    cam_data.lens = 150.0
    cam_data.sensor_width = 36.0
    cam_obj = bpy.data.objects.new("FrontCamera", cam_data)
    # Distance tuned so 430mm faceplate spans ~94.5% of horizontal frame at 1600x700
    cam_z = -0.0045  # centered vertically including the rubber feet underneath
    cam_obj.location = (0.0, -1.895, cam_z)
    cam_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    link_obj(cam_obj, col)
    scene.camera = cam_obj

    # 3/4 Beauty Perspective Camera (for showcase hero render)
    persp_data = bpy.data.cameras.new("PerspectiveCamera")
    persp_data.lens = 85.0
    persp_obj = bpy.data.objects.new("PerspectiveCamera", persp_data)
    persp_obj.location = (-0.52, -0.96, 0.24)
    direction = Vector((0.0, 0.03, -0.01)) - persp_obj.location
    persp_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    link_obj(persp_obj, col)

    return cam_obj, persp_obj


# ---------------------------------------------------------------------------
# CAMERA PROJECTION & RENDERING HELPERS
# ---------------------------------------------------------------------------

def project_point(scene, cam, world_pt: Vector):
    """Project a 3D world point to normalized image coords (x: 0..1 L->R, y: 0..1 Top->Bottom)."""
    co = world_to_camera_view(scene, cam, world_pt)
    return (float(co.x), float(1.0 - co.y))


def project_box_border(scene, cam, x0, x1, y0, y1, z0, z1, pad_px: int = 8):
    """
    Compute exact Blender render border (min_x, max_x, min_y_bl, max_y_bl) and
    pixel bounding rect {x, y, w, h} (top-left origin) for a 3D world region.
    """
    res_x = scene.render.resolution_x
    res_y = scene.render.resolution_y
    corners = [
        Vector((x, y, z))
        for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)
    ]
    xs, ys_bl = [], []
    for c in corners:
        p = world_to_camera_view(scene, cam, c)
        xs.append(p.x)
        ys_bl.append(p.y)

    px_x0 = max(0, int(math.floor(min(xs) * res_x)) - pad_px)
    px_x1 = min(res_x, int(math.ceil(max(xs) * res_x)) + pad_px)
    # Blender Y is bottom-up; convert to top-down pixel coords cleanly
    px_y0_top = max(0, int(math.floor((1.0 - max(ys_bl)) * res_y)) - pad_px)
    px_y1_top = min(res_y, int(math.ceil((1.0 - min(ys_bl)) * res_y)) + pad_px)

    border = (
        px_x0 / res_x,
        px_x1 / res_x,
        1.0 - (px_y1_top / res_y),
        1.0 - (px_y0_top / res_y),
    )
    rect = {
        "x": px_x0,
        "y": px_y0_top,
        "w": px_x1 - px_x0,
        "h": px_y1_top - px_y0_top,
    }
    return border, rect


def render_region(scene, out_path: str, border=None, samples: int = 48):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    scene.cycles.samples = samples
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    if border is not None:
        scene.render.use_border = True
        scene.render.use_crop_to_border = True
        scene.render.border_min_x, scene.render.border_max_x, scene.render.border_min_y, scene.render.border_max_y = border
    else:
        scene.render.use_border = False
        scene.render.use_crop_to_border = False
    scene.render.filepath = out_path
    bpy.ops.render.render(write_still=True)


def set_vu_backlight(mats, vu_lamps, enabled: bool):
    bsdf = mats["vu_scale"].node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Emission Strength"].default_value = 0.72 if enabled else 0.0
    for lamp in vu_lamps:
        lamp.data.energy = 2.4 if enabled else 0.0


def set_needles_visible(needles, visible: bool):
    for n_piv, n_bar in needles:
        n_bar.hide_render = not visible
        n_bar.hide_viewport = not visible


def set_cassette_state(cass_objs, mats, tape_type=None):
    """tape_type: None (empty bay), or 'norm' / 'fecr' / 'cro2'."""
    visible = tape_type is not None
    for obj in cass_objs["all"]:
        obj.hide_render = not visible
        obj.hide_viewport = not visible
    if visible:
        smat = mats[f"cassette_shell_{tape_type}"]
        lmat = mats[f"cassette_label_{tape_type}"]
        for s in cass_objs["shells"]:
            s.data.materials[0] = smat
        for l in cass_objs["labels"]:
            l.data.materials[0] = lmat


def render_standalone_spindle(scene, mats, out_path: str):
    """Render an isolated top-down/front transparent sprite of the 6-toothed spindle hub."""
    # Create an isolated temporary camera looking straight at Spindle_Left
    # Hide everything except Spindle_Left children
    spindle_l = bpy.data.objects["Spindle_Left"]
    spindle_parts = {spindle_l} | set(spindle_l.children_recursive)

    saved_vis = {}
    for obj in bpy.data.objects:
        if obj.type in ("MESH", "FONT"):
            saved_vis[obj.name] = obj.hide_render
            obj.hide_render = obj not in spindle_parts

    orig_cam = scene.camera
    orig_rx, orig_ry = scene.render.resolution_x, scene.render.resolution_y
    orig_transp = scene.render.film_transparent

    scam_data = bpy.data.cameras.new("SpindleCam")
    scam_data.type = "ORTHO"
    scam_data.ortho_scale = 0.0205
    scam = bpy.data.objects.new("SpindleCam", scam_data)
    scam.location = (spindle_l.location.x, spindle_l.location.y - 0.10, spindle_l.location.z)
    scam.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    scene.collection.objects.link(scam)

    scene.camera = scam
    scene.render.resolution_x = 128
    scene.render.resolution_y = 128
    scene.render.film_transparent = True
    render_region(scene, out_path, border=None, samples=48)

    # Restore everything
    scene.camera = orig_cam
    scene.render.resolution_x = orig_rx
    scene.render.resolution_y = orig_ry
    scene.render.film_transparent = orig_transp
    bpy.data.objects.remove(scam, do_unlink=True)
    bpy.data.cameras.remove(scam_data, do_unlink=True)
    for name, hv in saved_vis.items():
        bpy.data.objects[name].hide_render = hv


def build_and_render(mode: str, brand: str, samples: int, knob_frames: int):
    clear_scene()
    scene = bpy.context.scene
    deck_col = get_or_create_collection("Kazetofon_K1")
    studio_col = get_or_create_collection("Studio")

    mats = build_materials()

    # Build full 3D cassette deck
    build_faceplate_and_chassis(mats, deck_col)
    power_btn = build_power_button(mats, deck_col)
    build_phone_jack("Jack_Headphones", 6.3, 75.5, mats, deck_col)
    build_phone_jack("Jack_MicL", 89.2, 74.2, mats, deck_col)
    build_phone_jack("Jack_MicR", 93.7, 74.2, mats, deck_col)
    door_pivot, spindle_l, spindle_r, cass_objs = build_cassette_bay_and_door(mats, deck_col)
    key_pivots = build_piano_keys(mats, deck_col)
    reset_btn = build_tape_counter(mats, deck_col)
    vu_glass, vu_lamps, needles, vu_geom = build_vu_meter_housing(mats, deck_col, brand=brand)
    dolby_piv, tape_piv = build_switches(mats, deck_col)
    knob_piv = build_volume_knob(mats, deck_col)

    front_cam, persp_cam = setup_studio_and_camera(studio_col, transparent_bg=False)

    # Default pose for saving .blend: powered on look with needles visible at rest
    set_vu_backlight(mats, vu_lamps, True)
    set_needles_visible(needles, True)
    knob_piv.rotation_euler = (0.0, math.radians(-35.0), 0.0)  # ~6.3 on dial

    # Pack textures into .blend so user can open it standalone in Blender on Windows!
    try:
        bpy.ops.file.pack_all()
    except Exception as e:
        print("Warning packing textures:", e)
    bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH)
    print(f"Saved Blender project: {BLEND_PATH}")

    # ------------------------------------------------------------------
    # HERO RENDERS (white studio backdrop, for visual inspection & docs)
    # ------------------------------------------------------------------
    if mode in ("hero", "all"):
        scene.render.film_transparent = False
        scene.camera = front_cam
        scene.render.resolution_x = 1600
        scene.render.resolution_y = 740
        scene.render.resolution_percentage = 100
        set_vu_backlight(mats, vu_lamps, False)  # neutral daylight match to reference photo
        set_needles_visible(needles, True)
        render_region(scene, os.path.join(RENDER_DIR, "deck_hero.png"), samples=samples)

        # Warm backlit powered-on hero beauty view + 3/4 perspective render
        set_vu_backlight(mats, vu_lamps, True)
        needles[0][0].rotation_euler = (0.0, math.radians(-8.0), 0.0)
        needles[1][0].rotation_euler = (0.0, math.radians(4.0), 0.0)
        scene.camera = persp_cam
        scene.render.resolution_x = 1400
        scene.render.resolution_y = 840
        render_region(scene, os.path.join(RENDER_DIR, "deck_perspective.png"), samples=samples)
        # Restore needles
        needles[0][0].rotation_euler = (0.0, math.radians(-38.0), 0.0)
        needles[1][0].rotation_euler = (0.0, math.radians(-38.0), 0.0)

    # ------------------------------------------------------------------
    # LAYERED UI SPRITES + CAMERA-PROJECTED LAYOUT.JSON
    # ------------------------------------------------------------------
    if mode in ("assets", "all"):
        os.makedirs(ASSETS_DIR, exist_ok=True)
        os.makedirs(os.path.join(ASSETS_DIR, "knob"), exist_ok=True)

        scene.camera = front_cam
        scene.render.resolution_x = 1600
        scene.render.resolution_y = 700
        scene.render.resolution_percentage = 100
        scene.render.film_transparent = True

        # Hide static needles for all UI asset renders (drawn live at 60 FPS!)
        set_needles_visible(needles, False)
        set_cassette_state(cass_objs, mats, None)
        set_vu_backlight(mats, vu_lamps, False)
        knob_piv.rotation_euler = (0.0, math.radians(-135.0), 0.0)  # 0 position
        bpy.context.view_layer.update()

        layout = {
            "width": 1600,
            "height": 700,
            "brand": brand,
            "sprites": {},
            "controls": {},
        }

        # 1. Base chassis render (powered OFF, all switches default, empty cassette bay)
        render_region(scene, os.path.join(ASSETS_DIR, "deck_base.png"), border=None, samples=samples)

        # 2. Power button ON (depressed into faceplate)
        orig_power_y = power_btn.location.y
        power_btn.location.y = orig_power_y + 0.0062
        bpy.context.view_layer.update()
        b_pwr, r_pwr = project_box_border(
            scene, front_cam, ux(3.8), ux(8.8), -0.012, 0.005, vz(37.2), vz(22.2), pad_px=6
        )
        render_region(scene, os.path.join(ASSETS_DIR, "power_on.png"), border=b_pwr, samples=samples)
        layout["sprites"]["power_on"] = {"file": "power_on.png", **r_pwr}
        layout["controls"]["power"] = r_pwr
        power_btn.location.y = orig_power_y

        # 3. VU Meter Lit (warm tungsten lamps ON!) + VU Meter Unlit (lamps OFF)
        b_vu, r_vu = project_box_border(
            scene, front_cam, ux(60.3), ux(93.4), -0.003, 0.018, vz(49.8), vz(8.7), pad_px=4
        )
        set_vu_backlight(mats, vu_lamps, True)
        bpy.context.view_layer.update()
        render_region(scene, os.path.join(ASSETS_DIR, "vu_lit.png"), border=b_vu, samples=samples)
        layout["sprites"]["vu_lit"] = {"file": "vu_lit.png", **r_vu}
        set_vu_backlight(mats, vu_lamps, False)

        # Export exact projected pixel coordinates of VU needle pivots & clip box!
        pl_nx, pl_ny = project_point(scene, front_cam, vu_geom["pivot_l"])
        pr_nx, pr_ny = project_point(scene, front_cam, vu_geom["pivot_r"])
        tip_l = project_point(scene, front_cam, vu_geom["pivot_l"] + Vector((0.0, 0.0, vu_geom["needle_len"])))
        vu_top_l = project_point(scene, front_cam, Vector((vu_geom["x0"], 0.015, vu_geom["z1"])))
        vu_bot_r = project_point(scene, front_cam, Vector((vu_geom["x1"], 0.015, vu_geom["z0"])))
        layout["vu"] = {
            "clip": {
                "x": round(vu_top_l[0] * 1600, 1),
                "y": round(vu_top_l[1] * 700, 1),
                "w": round((vu_bot_r[0] - vu_top_l[0]) * 1600, 1),
                "h": round((vu_bot_r[1] - vu_top_l[1]) * 700, 1),
            },
            "left_pivot": {"x": round(pl_nx * 1600, 2), "y": round(pl_ny * 700, 2)},
            "right_pivot": {"x": round(pr_nx * 1600, 2), "y": round(pr_ny * 700, 2)},
            "needle_length": round((pl_ny - tip_l[1]) * 700, 2),
            "min_deg": -39.0,
            "zero_deg": 18.0,
            "max_deg": 39.0,
        }

        # 4. 7 Piano Keys pressed states (tight column crop per key so any combo overlays cleanly!)
        key_names = ["eject", "rew", "stop", "play", "ff", "rec", "pause"]
        key_u_bounds = [
            (11.15, 16.20),
            (16.20, 21.30),
            (21.30, 26.40),
            (26.40, 31.50),
            (31.50, 36.60),
            (36.60, 41.08),
            (41.08, 45.75),
        ]
        for idx, (kname, (u0, u1)) in enumerate(zip(key_names, key_u_bounds)):
            kp = key_pivots[idx]
            kp.rotation_euler = (math.radians(14.5), 0.0, 0.0)  # +X rotates -Y front nose downward!
            bpy.context.view_layer.update()
            b_k, r_k = project_box_border(
                scene, front_cam, ux(u0), ux(u1), -0.025, 0.008, vz(89.9), vz(77.4), pad_px=0
            )
            fname = f"key_{kname}_pressed.png"
            render_region(scene, os.path.join(ASSETS_DIR, fname), border=b_k, samples=samples)
            layout["sprites"][f"key_{kname}_pressed"] = {"file": fname, **r_k}
            layout["controls"][f"key_{kname}"] = r_k
            kp.rotation_euler = (0.0, 0.0, 0.0)

        # 5. Dolby NR switch ON (tilted UP -26 deg around +X)
        dolby_piv.rotation_euler = (math.radians(-26.0), 0.0, 0.0)
        bpy.context.view_layer.update()
        b_dlb, r_dlb = project_box_border(
            scene, front_cam, ux(56.0), ux(59.4), -0.022, 0.008, vz(87.0), vz(66.2), pad_px=4
        )
        render_region(scene, os.path.join(ASSETS_DIR, "dolby_on.png"), border=b_dlb, samples=samples)
        layout["sprites"]["dolby_on"] = {"file": "dolby_on.png", **r_dlb}
        layout["controls"]["dolby"] = r_dlb
        dolby_piv.rotation_euler = (math.radians(26.0), 0.0, 0.0)

        # 6. Tape Select lever positions: Fe-Cr (middle) and CrO2 (bottom)
        b_ts, r_ts = project_box_border(
            scene, front_cam, ux(62.2), ux(65.6), -0.019, 0.008, vz(85.8), vz(61.2), pad_px=4
        )
        for tname, tv in [("fecr", 73.8), ("cro2", 81.2)]:
            tape_piv.location.z = vz(tv)
            bpy.context.view_layer.update()
            fname = f"tape_{tname}.png"
            render_region(scene, os.path.join(ASSETS_DIR, fname), border=b_ts, samples=samples)
            layout["sprites"][f"tape_{tname}"] = {"file": fname, **r_ts}
        layout["controls"]["tape_select"] = r_ts
        tape_piv.location.z = vz(66.2)

        # 7. Tape Counter Reset button pressed + exact counter digit window rect
        orig_rst_y = reset_btn.location.y
        reset_btn.location.y = orig_rst_y + 0.0045
        bpy.context.view_layer.update()
        b_rst, r_rst = project_box_border(
            scene, front_cam, ux(53.2), ux(55.6), -0.010, 0.004, vz(22.2), vz(16.6), pad_px=4
        )
        render_region(scene, os.path.join(ASSETS_DIR, "counter_reset_pressed.png"), border=b_rst, samples=samples)
        layout["sprites"]["counter_reset_pressed"] = {"file": "counter_reset_pressed.png", **r_rst}
        layout["controls"]["counter_reset"] = r_rst
        reset_btn.location.y = orig_rst_y

        _, r_cnt = project_box_border(
            scene, front_cam, ux(47.45), ux(52.05), 0.002, 0.008, vz(25.4), vz(20.1), pad_px=0
        )
        layout["counter"] = r_cnt

        # 8. Cassette bay window geometry, spindle centers, and loaded 3D cassettes (NORM / Fe-Cr / CrO2)
        b_bay, r_bay = project_box_border(
            scene, front_cam, ux(16.8), ux(40.5), -0.002, 0.018, vz(51.8), vz(14.8), pad_px=2
        )
        for ttype in ("norm", "fecr", "cro2"):
            set_cassette_state(cass_objs, mats, ttype)
            bpy.context.view_layer.update()
            fname = f"cassette_{ttype}.png"
            render_region(scene, os.path.join(ASSETS_DIR, fname), border=b_bay, samples=samples)
            layout["sprites"][f"cassette_{ttype}"] = {"file": fname, **r_bay}
        set_cassette_state(cass_objs, mats, None)

        # Cassette door slightly open state (ejected forward outward: +14 deg around +X!)
        door_pivot.rotation_euler = (math.radians(14.0), 0.0, 0.0)
        bpy.context.view_layer.update()
        b_door, r_door = project_box_border(
            scene, front_cam, ux(12.2), ux(45.0), -0.025, 0.010, vz(69.0), vz(8.2), pad_px=4
        )
        render_region(scene, os.path.join(ASSETS_DIR, "door_open.png"), border=b_door, samples=samples)
        layout["sprites"]["door_open"] = {"file": "door_open.png", **r_door}
        layout["controls"]["cassette_door"] = r_door
        door_pivot.rotation_euler = (0.0, 0.0, 0.0)

        # Project exact left & right spindle centers + cassette reel viewing window!
        sl_nx, sl_ny = project_point(scene, front_cam, spindle_l.location)
        sr_nx, sr_ny = project_point(scene, front_cam, spindle_r.location)
        sl_edge = project_point(scene, front_cam, spindle_l.location + Vector((0.0088, 0.0, 0.0)))
        cw_tl = project_point(scene, front_cam, Vector((ux(22.2), 0.008, vz(26.6))))
        cw_br = project_point(scene, front_cam, Vector((ux(37.4), 0.008, vz(39.4))))
        layout["spindles"] = {
            "left": {"x": round(sl_nx * 1600, 2), "y": round(sl_ny * 700, 2)},
            "right": {"x": round(sr_nx * 1600, 2), "y": round(sr_ny * 700, 2)},
            "radius": round((sl_edge[0] - sl_nx) * 1600, 2),
            "cassette_window": {
                "x": round(cw_tl[0] * 1600, 1),
                "y": round(cw_tl[1] * 700, 1),
                "w": round((cw_br[0] - cw_tl[0]) * 1600, 1),
                "h": round((cw_br[1] - cw_tl[1]) * 700, 1),
            },
        }

        # Standalone transparent spindle hub sprite for crisp 60fps rotation
        render_standalone_spindle(scene, mats, os.path.join(ASSETS_DIR, "spindle_hub.png"))
        layout["sprites"]["spindle_hub"] = {"file": "spindle_hub.png", "w": 128, "h": 128}

        # 9. Rotating REC LEVEL / Master Volume Knob sequence (0..knob_frames-1 across -135..+135 deg)
        kx, kz = ux(76.6), vz(74.0)
        b_knob, r_knob = project_box_border(
            scene, front_cam, kx - 0.0285, kx + 0.0285, -0.026, 0.002,
            kz - 0.0285, kz + 0.0285, pad_px=4
        )
        knob_files = []
        # Note: around +Y axis pointing into screen, positive rotation turns counter-clockwise
        # looking from -Y, so -135 deg (value 0 at 7:30) -> +135 deg? Let's verify:
        # Vector (0, 0, +1) rotated by theta around Y: (sin(theta), 0, cos(theta)).
        # Wait: at theta = -135 deg, sin=-0.707 (LEFT = 7:30 o'clock!), cos=-0.707 (DOWN)!
        # At theta = 0 deg, (0, 0, +1) = 12 o'clock (value 5)!
        # At theta = +135 deg, sin=+0.707 (RIGHT = 4:30 o'clock!), cos=-0.707 (DOWN = value 10)!
        knob_samples = max(24, samples // 2)
        for i in range(knob_frames):
            frac = i / max(1, knob_frames - 1)
            ang_deg = -135.0 + 270.0 * frac
            knob_piv.rotation_euler = (0.0, math.radians(ang_deg), 0.0)
            bpy.context.view_layer.update()
            rel_name = f"knob/knob_{i:02d}.png"
            render_region(scene, os.path.join(ASSETS_DIR, rel_name), border=b_knob, samples=knob_samples)
            knob_files.append(rel_name)
        layout["knob"] = {
            **r_knob,
            "cx": round(r_knob["x"] + r_knob["w"] * 0.5, 1),
            "cy": round(r_knob["y"] + r_knob["h"] * 0.5, 1),
            "frames": knob_files,
        }

        # Interactive hotzones for Headphones & Mic jacks
        _, r_hp = project_box_border(
            scene, front_cam, ux(4.4), ux(8.2), -0.005, 0.002, vz(79.5), vz(71.5), pad_px=4
        )
        _, r_mic = project_box_border(
            scene, front_cam, ux(87.2), ux(95.6), -0.005, 0.002, vz(78.2), vz(70.2), pad_px=4
        )
        layout["controls"]["headphones"] = r_hp
        layout["controls"]["mic"] = r_mic

        # Save exact camera-projected layout.json!
        layout_path = os.path.join(ASSETS_DIR, "layout.json")
        with open(layout_path, "w", encoding="utf-8") as f:
            json.dump(layout, f, indent=2)
        print(f"Saved camera-projected layout manifest: {layout_path}")


def main():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []

    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["hero", "assets", "all"], default="hero")
    parser.add_argument("--brand", choices=["kazetofon", "sony"], default="kazetofon")
    parser.add_argument("--samples", type=int, default=48)
    parser.add_argument("--knob-frames", type=int, default=25)
    args = parser.parse_args(argv)

    build_and_render(args.mode, args.brand, args.samples, args.knob_frames)


if __name__ == "__main__":
    main()
