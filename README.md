# Clearance Cut

A Fusion 360 add-in with two commands:

- **Clearance Cut**: subtracts a tool body from one or more target bodies, with the
  tool grown by a clearance in every direction. The clearance is a user parameter,
  so the cut updates when you change it.
- **Undercut Removal**: makes the targets slide onto the tool along an insertion
  direction without touching it. It removes everything the tool, grown by the
  clearance, would hit on the way in.

Typical use: a guide or an implant that has to sit on a bone with a gap, and that
has to go on from one side without catching on the bone's undercuts.

## How to use

### Where the buttons are

Design workspace, **PSI** tab > **Implant** group: **Clearance Cut** and
**Undercut Removal**.

### Before you start

- The tool and the targets are **solid** bodies. Mesh bodies must be converted
  first, for example with Mesh to Part.
- The design must be parametric (timeline on).
- The tool cannot also be a target. The targets can be in different components.
- No external Python is needed. Everything runs inside Fusion.

### Clearance Cut

1. Click **Clearance Cut**.
2. **Tool body**: the body to subtract (for example the bone).
3. **Targets**: the bodies to cut (for example the guide).
4. Set **Parameter** and **Clearance**, then click **Cut**.

| Input | Default | What it does |
|---|---|---|
| **Tool body** | none | The body that is subtracted. It is not changed. |
| **Targets** | none | One or more bodies to cut. |
| **Parameter** | `clearance` | User parameter that holds the clearance. Created if missing; if it exists, its value is set to Clearance. |
| **Clearance** | 0.2 mm | How far the tool is grown in every direction. |
| **Preview** | off | Shows the cut live. Fast on simple bodies, slow on bones. |

**What you get**, in each target's component: Copy body (tool) > Offset Faces (=
parameter) > Combine Cut. Where Offset Faces fails (bones and other bodies made of
many NURBS patches), Offset surface > Stitch is used instead. Both stay linked to
the tool and to the parameter: edit either and the cut regenerates. If both fail,
the grown tool goes in a fixed base feature, named `<tool> +X mm (fixed)`, and that
cut does not follow the parameter.

### Undercut Removal

1. Click **Undercut Removal**.
2. **Tool body** and **Targets**, as above.
3. **Direction**: a line, edge or axis, or a plane (its normal).
4. **Towards** (optional): a vertex or point. The arrow turns to point to its side
   of the tool. Clicking the arrow still flips it.
5. The arrow is the direction in which the **targets move** to sit on the tool.
6. Set **Clearance** and **Step**, then click OK. A progress bar shows the
   positions done; **Cancel** leaves the design unchanged.

| Input | Default | What it does |
|---|---|---|
| **Clearance** | 0.2 mm | Gap kept between the tool and the targets along the whole insertion. |
| **Step** | 0.2 mm | The tool is subtracted at positions this far apart along the arrow. Smaller: smoother cut face, slower. |
| **Show undercut** | off | Previews in red the material to remove, at twice the step. Recomputed on every change. |
| **Verify insertion** | on | After the cut, moves the tool along the arrow and measures any overlap with the cut targets. |
| **Keep removed material (hidden)** | off | Keeps the removed material as a hidden body. |

**What you get**, per target: a base feature `Undercut of <target> (<tool>)` with
the material to remove, and a Combine cut `Undercut cut <target>`. This result is
**static**: after changing the tool, the direction or the clearance, delete those
two features and run the command again.

**The report** gives, per target: the volume removed, the number of positions, the
grown clearance, the guaranteed clearance, the worst overlap found by the
verification (should be 0) and the minimum gap at the seated position.

### Known limits

- Undercut Removal guarantees at least **clearance - step/2** at every position of
  the insertion. The cut face has ripples up to step/2 deep. If the step is more
  than twice the clearance, the tool is grown to step/2 so the guarantee stays at 0.
- Undercut Removal is static, see above.
- On bones, growing the tool can take tens of seconds. Fusion is much slower when the
  machine is short of memory: restart Fusion before a heavy run.

## How it works

**Clearance Cut** grows a copy of the tool with features, in the order above, so
everything stays parametric.

**Undercut Removal**: in a target's frame, the tool travels along the arrow, from far
away to where it sits. It occupies `tool + s*d` for every `s >= 0`, and everything it
passes through must be empty.

1. The tool is cropped to the part that can reach the targets (a box around the
   targets, extended along the arrow) and grown once by the clearance. Offset Faces
   is tried first; on bones, the faces are thickened one by one and joined, with
   tubes on sharp edges.
2. In the `TemporaryBRepManager` (nothing in the timeline yet), the grown tool is
   subtracted from a copy of each target. It is placed `step` apart along the arrow,
   only over the stretch where it can touch that target.
3. Any point of the path is at most step/2 from one of those positions. That gives
   the clearance - step/2 guarantee, with exact booleans and no other approximation.
4. Where the kernel fails on nearly coincident faces (for example, when it runs again
   on a target that is already cut), that position is retried a few micrometres
   further along.
5. The removed material is the target minus the cut copy. It goes in the base
   feature and is cut from the real target.

An exact sweep (silhouette walls + Boundary Fill) was tried first. It failed on bone
NURBS, where walls are tangent to the surface.

Measured on a distal radius test case (bone 340 faces, guide 1141 mm3, clearance
0.5 mm, step 0.2 mm, Fusion with free memory):

| Step | Measured |
|---|---|
| Crop | 340 -> 67 faces |
| Grow (thicken per face) | 8-14 s |
| Subtraction | 98 positions, 12-15 s |
| Removed | 77 mm3, three directions within 2% |
| Verification | 0 mm3 overlap, gap 0.500 mm |

## Install

Windows:

```
powershell -ExecutionPolicy Bypass -File install.ps1
```

Any platform: in Fusion open **Utilities > Add-Ins > Scripts and Add-Ins**, then on
the *Add-Ins* tab click **+** and pick the cloned folder.

The first time, start it: **Utilities > Add-Ins > Scripts and Add-Ins > Add-Ins >
ClearanceCut > Run**, and tick **Run on Startup**.

## Files

| | |
|---|---|
| `ClearanceCut.py` | Shell: lifecycle, the two commands and the optional dev bridge. |
| `cc_core.py` | All the Fusion-side work. It hot-reloads on every command event. |
| `psi_tab.py` | The shared PSI toolbar tab, from the [PSI suite](https://github.com/iagoandreu/fusion-psi-suite). |
| `tools/cc.py` | Dev-bridge client. The bridge is on only when `devbridge.on` exists. |
| `tools/make_icons.py` | Draws the toolbar icons. |

## Licence

MIT, Iago Andreu.
