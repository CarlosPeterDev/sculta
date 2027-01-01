#!/usr/bin/env python3
"""High-detail, mobile-preview Cybertruck-inspired asset generator for Blender."""
import argparse
import math
import os
import random
import sys
from array import array
from pathlib import Path

import bpy
import bmesh
from mathutils import Vector

def cli_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--preview-dir", required=True)
    p.add_argument("--quality", default="high")
    return p.parse_args(argv)

def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.cameras, bpy.data.lights, bpy.data.images):
        for block in list(datablocks):
            if block.users == 0:
                datablocks.remove(block)

def image_texture(name, size=512, mode="steel"):
    img = bpy.data.images.new(name, width=size, height=size, alpha=True)
    pixels = array("f")
    rng = random.Random(731)
    for y in range(size):
        for x in range(size):
            n = rng.uniform(-0.012, 0.012)
            if mode == "steel":
                grain = 0.018 * math.sin(y * 1.7 + 0.35 * math.sin(x * 0.07)) + n
                r, g, b = 0.69 + grain, 0.715 + grain, 0.745 + grain
            elif mode == "rubber":
                grain = rng.uniform(-0.025, 0.015)
                r, g, b = 0.035 + grain, 0.041 + grain, 0.048 + grain
            else:
                grain = rng.uniform(-0.018, 0.018)
                r, g, b = 0.45 + grain, 0.48 + grain, 0.52 + grain
            pixels.extend((max(0.0,min(1.0,r)), max(0.0,min(1.0,g)), max(0.0,min(1.0,b)), 1.0))
    img.pixels.foreach_set(pixels)
    img.pack()
    return img

def material(name, color, metallic=0.0, roughness=0.4, transmission=0.0, emission=None, texture_mode=None):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1.0)
    m.use_nodes = True
    bs = m.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = (*color, 1.0)
    bs.inputs["Metallic"].default_value = metallic
    bs.inputs["Roughness"].default_value = roughness
    if "Transmission" in bs.inputs:
        bs.inputs["Transmission"].default_value = transmission
    if "Coat Weight" in bs.inputs:
        bs.inputs["Coat Weight"].default_value = 0.28 if metallic > 0.6 else 0.08
        bs.inputs["Coat Roughness"].default_value = 0.22
    elif "Clearcoat" in bs.inputs:
        bs.inputs["Clearcoat"].default_value = 0.28 if metallic > 0.6 else 0.08
        bs.inputs["Clearcoat Roughness"].default_value = 0.22
    if emission:
        socket = bs.inputs.get("Emission Color") or bs.inputs.get("Emission")
        if socket:
            socket.default_value = (*emission, 1.0)
        strength = bs.inputs.get("Emission Strength")
        if strength:
            strength.default_value = 2.0
    if texture_mode:
        img = image_texture(name + "_microtexture", 512, texture_mode)
        tex = m.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = img
        tex.interpolation = "Linear"
        m.node_tree.links.new(tex.outputs["Color"], bs.inputs["Base Color"])
    return m

def assign(obj, mat):
    if mat:
        obj.data.materials.append(mat)
    return obj

def bevel_obj(obj, amount=0.025, segments=3):
    if amount > 0:
        mod = obj.modifiers.new("Precision edge radii", "BEVEL")
        mod.width = amount
        mod.segments = segments
        mod.limit_method = "ANGLE"
        mod.angle_limit = math.radians(22)
        mod.profile = 0.5
        mod2 = obj.modifiers.new("Weighted corner normals", "WEIGHTED_NORMAL")
        mod2.keep_sharp = True
    return obj

def cube(name, loc, scale, mat, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    assign(obj, mat)
    return bevel_obj(obj, bevel, 3)

def mesh_obj(name, verts, faces, mat, bevel=0.0):
    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    if bm.faces:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return bevel_obj(obj, bevel, 2)

def cylinder(name, loc, radius, depth, mat, vertices=64):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, end_fill_type="NGON", location=loc, rotation=(math.pi/2,0,0))
    obj = bpy.context.object
    obj.name = name
    assign(obj, mat)
    bevel_obj(obj, 0.012, 2)
    for p in obj.data.polygons:
        p.use_smooth = len(p.vertices) == 4
    return obj

def torus(name, loc, major, minor, mat, rotation=(math.pi/2,0,0), major_segments=72, minor_segments=20):
    bpy.ops.mesh.primitive_torus_add(major_segments=major_segments, minor_segments=minor_segments, location=loc, rotation=rotation, major_radius=major, minor_radius=minor)
    obj = bpy.context.object
    obj.name = name
    assign(obj, mat)
    for p in obj.data.polygons:
        p.use_smooth = True
    return obj

def uv_unwrap(obj):
    if obj.type != "MESH":
        return
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(island_margin=0.015)
    bpy.ops.object.mode_set(mode="OBJECT")

def extruded_profile(name, profile, half_width, mat):
    n = len(profile)
    verts = [(x,-half_width,z) for x,z in profile] + [(x,half_width,z) for x,z in profile]
    faces = [tuple(range(n-1,-1,-1)), tuple(range(n,2*n))]
    for i in range(n):
        j=(i+1)%n
        faces.append((i,j,n+j,n+i))
    obj = mesh_obj(name, verts, faces, mat, 0.018)
    return obj

def make_arch_trim(xc, yc, zc, side, mat):
    verts=[]; faces=[]
    steps=48
    for i in range(steps+1):
        a=math.pi*i/steps
        for rr in (0.535,0.585):
            verts.append((xc+rr*math.cos(a), yc+side*0.012, zc+rr*math.sin(a)))
    for i in range(steps):
        k=i*2
        faces.append((k,k+1,k+3,k+2))
    return mesh_obj("Black wheel-arch flare", verts, faces, mat, 0.0)

def build_model():
    steel=material("Brushed 300-series stainless steel", (0.69,0.715,0.745), .88, .27, texture_mode="steel")
    darksteel=material("Dark satin stainless trim", (.105,.12,.14), .72, .32)
    black=material("Graphite polymer trim", (.018,.023,.03), .08, .48)
    rubber=material("All-terrain tire rubber", (.035,.041,.048), .0, .84, texture_mode="rubber")
    glass=material("Deep smoked laminated glass", (.012,.025,.04), .22, .12, transmission=.12)
    alloy=material("Machined forged alloy", (.48,.54,.61), .92, .2)
    alloy_dark=material("Wheel inset graphite", (.055,.07,.085), .78, .29)
    red=material("Brake caliper red", (.58,.025,.018), .48, .3)
    white_led=material("Cool white LED", (.78,.9,1.0), .05, .18, emission=(.78,.9,1.0))
    red_led=material("Rear red LED", (.8,.012,.018), .05, .18, emission=(1.0,.008,.012))
    amber=material("Amber marker", (1.0,.22,.015), .08, .2, emission=(1.0,.12,.005))
    interior=material("Interior charcoal", (.025,.032,.042), .08, .62)
    seatmat=material("Seat leather", (.045,.055,.068), .02, .7)
    rubber_black=black

    # Lower body silhouette with genuine open wheel-arch cut-outs.
    profile=[(-2.92,1.38),(-2.78,1.48),(-2.58,1.51),(-1.12,1.53),(1.10,1.53),(2.58,1.42),(2.92,1.23),(2.96,.76),(2.55,.68)]
    for xc in (1.62,-1.62):
        # lower contour travels from the outer front edge toward the rear
        for i in range(1,25):
            a=math.pi*i/24
            profile.append((xc+.535*math.cos(a), .62+.535*math.sin(a)))
        if xc==1.62:
            profile.append((-.99,.68))
    profile.extend([(-2.56,.68),(-2.92,.78)])
    body=extruded_profile("One-piece armored lower body with wheel openings",profile,1.035,steel)

    # Front and rear faceted bumper structures.
    cube("Front structural bumper",(3.0,0,.64),(.22,2.12,.23),black,.045)
    cube("Rear structural bumper",(-2.99,0,.64),(.22,2.12,.23),black,.045)
    cube("Front skid plate",(2.58,0,.48),(.66,1.72,.11),darksteel,.035)
    cube("Rear underbody diffuser",(-2.52,0,.46),(.62,1.72,.10),black,.025)
    cube("Underbody battery enclosure",(0,0,.47),(4.85,1.72,.22),black,.06)
    for sy in (-1,1):
        cube("Rocker side step",(0,sy*1.10,.49),(3.25,.14,.13),darksteel,.035)

    # Cabin: a crisp wedge with a low nose, flat roof and sloped rear glass.
    cab_verts=[
        (.58,-.83,2.18),(.58,.83,2.18),(-.82,.83,2.18),(-.82,-.83,2.18),
        (1.48,-1.00,1.53),(1.48,1.00,1.53),(-1.36,1.00,1.53),(-1.36,-1.00,1.53)
    ]
    cab_faces=[(0,1,2,3),(0,4,5,1),(3,2,6,7),(0,3,7,4),(1,5,6,2)]
    mesh_obj("Faceted stainless cabin frame",cab_verts,cab_faces,steel,.012)
    # Panoramic roof, windscreen and rear window are separate flush glass surfaces.
    mesh_obj("Panoramic roof glazing",[(.48,-.77,2.19),(.48,.77,2.19),(-.72,.77,2.19),(-.72,-.77,2.19)],[(0,1,2,3)],glass)
    mesh_obj("Single-piece raked windshield",[(1.445,-.88,1.59),(1.445,.88,1.59),(.61,.78,2.145),(.61,-.78,2.145)],[(0,1,2,3)],glass)
    mesh_obj("Sloped rear cabin glass",[(-1.29,-.84,1.61),(-1.29,.84,1.61),(-.79,.77,2.145),(-.79,-.77,2.145)],[(0,1,2,3)],glass)
    for sy in (-1,1):
        # Broad side window with narrow stainless pillars around the perimeter.
        mesh_obj("Dark side window",[
            (-1.12,sy*.846,1.66),(.42,sy*.846,1.66),(.47,sy*.846,2.115),(-.73,sy*.846,2.115)
        ],[(0,1,2,3)],glass)
        cube("A-pillar stainless edge",(.54,sy*.86,1.91),(.075,.045,.56),steel,.018)
        cube("Rear cab pillar",(-.91,sy*.87,1.90),(.075,.045,.55),steel,.018)
        cube("Window beltline trim",(-.32,sy*.86,1.635),(1.55,.035,.035),darksteel,.008)

    # Pickup bed, liner, side rails and tonneau cover.
    cube("Deep pickup bed liner",(-2.05,0,1.36),(1.45,1.56,.07),black,.025)
    for sy in (-1,1):
        cube("Raised stainless bed sidewall",(-2.05,sy*.94,1.48),(1.55,.10,.30),steel,.025)
        cube("Bed rail dark cap",(-2.05,sy*.95,1.64),(1.58,.12,.045),black,.015)
    cube("Tonneau cover",( -2.05,0,1.54),(1.40,1.72,.055),darksteel,.025)
    for x in (-2.58,-2.30,-2.02,-1.74,-1.46):
        cube("Tonneau cover rib",(x,0,1.574),(.018,1.64,.012),black,.004)

    # Interior details visible through the dark glazing.
    cube("Cabin floor",(0,0,1.48),(2.18,1.52,.10),interior,.025)
    cube("Wide dashboard",(1.03,0,1.72),(.30,1.48,.22),interior,.055)
    cube("Floating center console",(.05,0,1.60),(.72,.36,.18),black,.055)
    for sy in (-1,1):
        cube("Front seat cushion",(-.10,sy*.40,1.68),(.48,.43,.16),seatmat,.075)
        seatback=cube("Front seat back",(-.38,sy*.40,1.91),(.16,.43,.50),seatmat,.07)
        seatback.rotation_euler[1]=math.radians(-8)
        cube("Rear seat cushion",(-.92,sy*.39,1.67),(.40,.40,.14),seatmat,.06)

    # Four wide all-terrain tires, forged wheels, spokes, discs and calipers.
    wheel_x=(-1.62,1.62)
    for x in wheel_x:
        for sy in (-1,1):
            y=sy*1.08
            torus("All-terrain tire", (x,y,.62), .405,.145,rubber, major_segments=96,minor_segments=32)
            # Raised sidewall bead and subtle sidewall lettering bands.
            torus("Tire sidewall bead",(x,sy*1.205,.62),.315,.018,rubber,major_segments=72,minor_segments=12)
            cylinder("Ventilated brake rotor",(x,sy*1.205,.62),.285,.045,darksteel)
            cylinder("Forged alloy wheel face",(x,sy*1.235,.62),.285,.075,alloy)
            torus("Machined rim lip",(x,sy*1.278,.62),.255,.018,alloy,major_segments=72,minor_segments=12)
            cylinder("Graphite wheel center",(x,sy*1.282,.62),.105,.025,alloy_dark,48)
            cylinder("Center cap",(x,sy*1.301,.62),.055,.018,alloy,40)
            for k in range(8):
                a=2*math.pi*k/8
                sp=cube("Forged wheel spoke",(x+.17*math.sin(a),sy*1.292,.62+.17*math.cos(a)),(.055,.045,.205),alloy,.018)
                sp.rotation_euler[1]=a
            cal=cube("Red performance brake caliper",(x+.22,sy*1.19,.66),(.11,.09,.28),red,.025)
            # Deep tire tread blocks around the circumference.
            for k in range(48):
                a=2*math.pi*k/48
                tx=x+.535*math.sin(a)
                tz=.62+.535*math.cos(a)
                block=cube("Directional all-terrain tread block",(tx,y,tz),(.105,.19,.045),rubber,.012)
                block.rotation_euler[1]=a
            for sy2 in (-1,1):
                make_arch_trim(x,sy*1.045,.62,sy,black)
    # Door cuts, flush handles, mirrors and lower protective trim.
    for sy in (-1,1):
        cube("Front door vertical shut line",(.38,sy*1.047,1.08),(.014,.012,.68),darksteel,.004)
        cube("Rear door vertical shut line",(-.72,sy*1.047,1.08),(.014,.012,.68),darksteel,.004)
        cube("Flush door handle",(.10,sy*1.064,1.37),(.24,.028,.035),black,.012)
        cube("Mirror arm",(.92,sy*1.05,1.60),(.22,.065,.055),black,.018)
        cube("Angular side mirror",(.98,sy*1.13,1.64),(.22,.19,.14),steel,.035)
        cube("Mirror dark glass",(.98,sy*1.232,1.64),(.14,.012,.085),glass,.01)
        cube("Lower side accent strip",(-.10,sy*1.055,.79),(2.65,.025,.045),black,.01)

    # Front fascia and signature full-width LED light bar.
    cube("Front black fascia",(2.965,0,1.13),(.07,1.82,.18),black,.025)
    cube("Full-width white LED signature",(3.012,0,1.145),(.025,1.70,.045),white_led,.012)
    for sy in (-1,1):
        cube("Front corner lamp",(2.97,sy*.86,1.12),(.045,.045,.10),white_led,.012)
        cube("Amber side marker",(2.72,sy*1.025,1.30),(.035,.025,.10),amber,.01)
    # Rear light bar and tailgate.
    cube("Rear tailgate inset",(-2.935,0,1.14),(.045,1.72,.15),black,.018)
    cube("Full-width red rear LED",(-2.972,0,1.15),(.022,1.62,.035),red_led,.01)
    cube("Rear license plate recess",(-2.97,0,.88),(.025,.48,.20),darksteel,.012)
    # Small, understated badging.
    cube("Front lower badge",(2.93,0,.91),(.025,.16,.045),alloy,.008)

    # Improve normals and smooth curved components while retaining faceted body planes.
    for obj in list(bpy.context.scene.objects):
        if obj.type == "MESH":
            for poly in obj.data.polygons:
                poly.use_smooth = obj.name.startswith(("All-terrain tire","Tire sidewall","Machined rim"))
            if obj.name in ("One-piece armored lower body with wheel openings","Faceted stainless cabin frame"):
                bevel_obj(obj, .018, 2)
    return [o for o in bpy.context.scene.objects if o.type=="MESH"]

def add_studio():
    floor_mat=material("Studio floor",(.022,.03,.043),.12,.42)
    cube("Studio floor",(0,0,.12),(200,200,.12),floor_mat,0)
    world=bpy.data.worlds.new("Dark automotive studio") if not bpy.data.worlds else bpy.data.worlds[0]
    bpy.context.scene.world=world
    world.use_nodes=True
    world.node_tree.nodes["Background"].inputs[0].default_value=(.035,.045,.065,1)
    world.node_tree.nodes["Background"].inputs[1].default_value=.32
    def area(name,loc,power,color,size,target=(0,0,1)):
        bpy.ops.object.light_add(type="AREA",location=loc)
        l=bpy.context.object; l.name=name; l.data.energy=power; l.data.color=color; l.data.shape="DISK"; l.data.size=size
        l.rotation_euler=(Vector(target)-l.location).to_track_quat("-Z","Y").to_euler()
    area("Large softbox key",(4,-5,7),1700,(.78,.86,1.0),6)
    area("Long stainless reflection strip",(-1,4,6),2100,(.72,.82,1.0),7)
    area("Warm front fill",(6,3,3.8),900,(1.0,.78,.58),4)
    area("Rear rim light",(-5,-2,4.5),1400,(.42,.62,1.0),4)

def camera_at(name, loc, target, lens=55, ortho=None):
    bpy.ops.object.camera_add(location=loc)
    cam=bpy.context.object; cam.name=name
    cam.rotation_euler=(Vector(target)-cam.location).to_track_quat("-Z","Y").to_euler()
    cam.data.lens=lens
    if ortho:
        cam.data.type="ORTHO"; cam.data.ortho_scale=ortho
    return cam

def render_view(path, loc, target, resolution=(960,720), ortho=7.4):
    scene=bpy.context.scene
    cam=camera_at("Preview camera",loc,target,ortho=ortho)
    scene.camera=cam
    scene.render.resolution_x=resolution[0]; scene.render.resolution_y=resolution[1]; scene.render.resolution_percentage=100
    scene.render.image_settings.file_format="PNG"
    scene.render.filepath=str(path)
    bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(cam,do_unlink=True)

def main():
    args=cli_args()
    output=Path(args.output).resolve(); preview=Path(args.preview_dir).resolve()
    output.parent.mkdir(parents=True,exist_ok=True); preview.mkdir(parents=True,exist_ok=True)
    clear_scene()
    model_objects=build_model()
    # UV unwrap all exported meshes for image-based material portability.
    for obj in model_objects:
        uv_unwrap(obj)
    # Export only the vehicle; studio ground, cameras and lights are not part of the GLB.
    bpy.ops.object.select_all(action="DESELECT")
    for obj in model_objects: obj.select_set(True)
    bpy.context.view_layer.objects.active=model_objects[0]
    bpy.ops.export_scene.gltf(filepath=str(output),export_format="GLB",use_selection=True,export_apply=True,export_texcoords=True,export_normals=True,export_materials="EXPORT",export_cameras=False,export_lights=False)
    # Render premium product previews separately from the game asset.
    add_studio()
    scene=bpy.context.scene
    scene.render.engine="CYCLES"
    scene.cycles.samples=32 if args.quality=="high" else 16
    scene.cycles.use_denoising=True
    scene.render.image_settings.file_format="PNG"
    scene.view_settings.view_transform="AgX"
    scene.render.film_transparent=False
    # Portrait hero frame: deliberately fill the phone screen, not a tiny car in a huge canvas.
    render_view(preview/"phone.png",(7.6,-9.2,4.5),(0,0,1.13),(1080,1350),7.2)
    render_view(preview/"iso.png",(7.6,-9.2,4.5),(0,0,1.10),(1200,900),7.0)
    render_view(preview/"front.png",(8.8,-.2,2.8),(0,0,1.1),(960,720),7.1)
    render_view(preview/"side.png",(0,-10,3.1),(0,0,1.05),(960,720),7.0)
    render_view(preview/"rear.png",(-8.8,-.2,2.8),(0,0,1.1),(960,720),7.1)
    print("BLENDER_ASSET_EXPORT_OK="+str(output))
    print("BLENDER_PREVIEWS_OK="+str(preview))

if __name__=="__main__":
    main()
